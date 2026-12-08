import json

import httpx

from contracts.schemas import AuditRequest, EvidenceAnchor
from engine import EvidenceAuditEngine
from engine.claim_extractor import (
    condense_paper_for_llm,
    extract_claims,
    extract_local,
    profile_from_text,
    requested_works,
)
from engine.config import EngineConfig
from engine.ethics.evidence_locator import SourceText, locate, resolve_verbatim_span
from engine.llm_client import StructuredClient
from engine.retriever import AcademicRetriever, parse_openalex


def test_resolve_verbatim_span_across_pdf_margin_numbers_headers_and_hyphens():
    raw_pdf = (
        "[Page 1]\n"
        "Under review as a conference paper at ICLR 2027\n"
        "040\n"
        "1 Introduction\n"
        "041\n"
        "When compared to state-of-the-art planners, our fine-\n"
        "042\n"
        "tuning method achieves perfor-\n"
        "[Page 2]\n"
        "Under review as a conference paper at ICLR 2027\n"
        "mance superior to Diffusion Planner on nuPlan.\n"
    )
    clean_quote = (
        "When compared to state-of-the-art planners, our fine-tuning method "
        "achieves performance superior to Diffusion Planner on nuPlan."
    )
    span = resolve_verbatim_span(clean_quote, raw_pdf)
    assert span is not None
    anchor = EvidenceAnchor(
        anchor_id="A1",
        source_type="target_paper",
        title="Test PDF",
        venue_or_source="投稿材料",
        quote=clean_quote,
    )
    located = locate(anchor, SourceText(raw_pdf, raw_pdf))
    assert located is not None
    assert located.quote == raw_pdf[slice(*located.char_span)]
    assert located.page == 1
    assert located.section == "1 Introduction"


def test_table_legends_and_bibliography_titles_do_not_pollute_claims_or_profile():
    raw_pdf = (
        "[Page 1]\n"
        "Abstract\n"
        "We propose a closed-loop trajectory planner for autonomous driving on nuPlan. "
        "Our planner outperforms Diffusion Policy on Test14-hard.\n\n"
        "Table 1: Main results. Bold and underlined values denote best and second-best results "
        "within each comparison. The best results from each section are highlighted in bold.\n\n"
        + ("Method details on trajectory generation and closed-loop execution. " * 40)
        + "\n\nReferences\n"
        "Yang et al. Diffusion-ES: Gradient-free Planning with Diffusion Models for Autonomous "
        "Driving and Zero-Shot Instruction Following. CVPR 2024.\n"
    )
    prof = profile_from_text(raw_pdf)
    assert "instruction following" not in prof.tasks
    local = extract_local(raw_pdf, "", "comprehensive")
    assert len(local.claims) == 1
    assert "outperforms Diffusion Policy" in local.claims[0].quote
    assert all("Bold and underlined" not in c.quote for c in local.claims)
    assert all("highlighted in bold" not in c.quote for c in local.claims)


def test_condense_paper_preserves_experiments_and_requested_works_catches_eg():
    body = (
        "Abstract\n" + ("Intro text. " * 800)
        + "\n\n5 Experiments\nTable 1 shows 91.58 closed-loop score on Test14-hard.\n\n"
        + "References\n" + ("Ref entry. " * 2500)
        + "\n\nAppendix A Additional Ablations\nWithout EMA weights Flow Planner drops by 3.1 points."
    )
    condensed = condense_paper_for_llm(body, budget=18000)
    assert "91.58 closed-loop score" in condensed
    assert "Without EMA weights Flow Planner" in condensed
    works = requested_works(
        "It would be better if the authors can compare with more recent methods, eg, IP-Adapter."
    )
    assert "IP-Adapter" in works


def test_openalex_parser_and_seed_isolation_in_live_mode(tmp_path):
    oa_payload = {
        "results": [
            {
                "id": "https://openalex.org/W4386000001",
                "display_name": "IP-Adapter: Text Compatible Image Prompt Adapter for Text-to-Image Diffusion Models",
                "publication_date": "2023-08-13",
                "cited_by_count": 610,
                "doi": "https://doi.org/10.48550/arxiv.2308.06721",
                "authorships": [{"author": {"display_name": "Hu Ye"}}],
                "abstract_inverted_index": {
                    "We": [0],
                    "present": [1],
                    "IP-Adapter": [2],
                    "for": [3],
                    "text-to-image": [4],
                    "diffusion.": [5],
                },
            }
        ]
    }
    parsed = parse_openalex(oa_payload)
    assert len(parsed) == 1
    assert parsed[0].paper_id == "arxiv:2308.06721"
    assert parsed[0].passages[0].text == "We present IP-Adapter for text-to-image diffusion."

    def reply(req):
        if req.url.host == "api.openalex.org":
            return httpx.Response(200, json=oa_payload)
        if req.url.host == "export.arxiv.org":
            return httpx.Response(200, text='<feed xmlns="http://www.w3.org/2005/Atom"></feed>')
        return httpx.Response(200, json={"data": []})

    cfg = EngineConfig(api_key="test", cache_dir=tmp_path / "cache")
    retriever = AcademicRetriever(cfg, httpx.MockTransport(reply), enable_openalex=True)
    hits = retriever.search(["IP-Adapter text-to-image diffusion"], cutoff="2024-10-01", named_works=("IP-Adapter",))
    assert [p.paper_id for p in hits] == ["arxiv:2308.06721"]
    assert all("SnapKV" not in p.title and "follow instructions" not in p.title for p in hits)


def test_standalone_paper_claim_deliberation_grounds_internal_caveats_and_blocks_circular_sota(tmp_path):
    paper = (
        "1 Introduction\n"
        "Our planner achieves state-of-the-art closed-loop performance across all nuPlan benchmarks.\n\n"
        "5 Experiments\n"
        "On Test14-hard, our planner improves over Diffusion Planner from 89.87 to 91.58. "
        "However, on Val14 and Test14-random, PlannerRFT achieves 94.34 and outperforms our planner (92.10)."
    )

    def reply(req):
        if req.url.host != "api.deepseek.com":
            return httpx.Response(200, json={"data": []}) if "semanticscholar" in req.url.host else httpx.Response(
                200, text='<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
            )
        user_payload = json.loads(json.loads(req.content)["messages"][1]["content"])
        if "paper" in user_payload:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "profile": {
                                            "tasks": ["closed-loop performance"],
                                            "datasets": ["nuPlan"],
                                            "baselines": ["Diffusion Planner", "PlannerRFT"],
                                        },
                                        "claims": [
                                            {
                                                "source": "paper_claim",
                                                "dispute_type": "missing_baseline",
                                                "quote": "Our planner achieves state-of-the-art closed-loop performance across all nuPlan benchmarks.",
                                            }
                                        ],
                                        "search_queries": ["diffusion planner nuPlan closed-loop"],
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        claim_entry = user_payload["claims"][0]
        # Verify self-quote was excluded from independent submission evidence!
        assert all(
            "achieves state-of-the-art closed-loop performance" not in e["quote"]
            for e in claim_entry["evidence"]
        )
        sup_id = next(e["anchor_id"] for e in claim_entry["evidence"] if "89.87 to 91.58" in e["quote"])
        opp_id = next(e["anchor_id"] for e in claim_entry["evidence"] if "PlannerRFT achieves 94.34" in e["quote"])
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "assessments": [
                                        {
                                            "claim_id": claim_entry["claim_id"],
                                            "verdict": "partially_supported",
                                            "confidence": 0.88,
                                            "findings": [
                                                {
                                                    "clause": "closed-loop performance",
                                                    "basis": "paper_report",
                                                    "stance": "supporting",
                                                    "anchor_ids": [sup_id],
                                                },
                                                {
                                                    "clause": "across all nuPlan benchmarks",
                                                    "basis": "experimental_scope",
                                                    "stance": "opposing",
                                                    "anchor_ids": [opp_id],
                                                },
                                            ],
                                            "reasoning": f"{sup_id} 显示该方法在 Test14-hard 上优于基座模型，但 {opp_id} 表明在 Val14 与 Test14-random 上 PlannerRFT 分数更高，不能泛化为全基准最先进。",
                                            "recommendation": "建议将领先表述严格限定于 Test14-hard 子集，并在摘要中说明 Val14 与 Test14-random 上与 PlannerRFT 的差距。",
                                        }
                                    ]
                                }
                            )
                        }
                    }
                ]
            },
        )

    cfg = EngineConfig(api_key="test", cache_dir=tmp_path / "cache")
    engine = EvidenceAuditEngine(cfg, httpx.MockTransport(reply))
    res = engine.run_audit(AuditRequest(paper_title="Planner Paper", paper_text=paper, review_text=""))
    assert len(res.verdicts) == 1
    v = res.verdicts[0]
    assert v.verdict == "partially_supported"
    assert v.confidence == 0.88
    assert v.supporting_anchor_ids and v.opposing_anchor_ids
    assert "PlannerRFT" in v.reasoning


def test_numeric_polarity_decimal_percent_and_word_boundary_safety():
    # Codex Release Gate #2: never confuse +1.62 with -1.62, 1.62 with 16.2, 4.58% with 4.58, or accuracy with inaccuracy.
    assert resolve_verbatim_span("accuracy improved", "The inaccuracy improved after calibration.") is None
    assert resolve_verbatim_span("+1.62", "Table 2 delta on Hard is −1.62 points.") is None
    assert resolve_verbatim_span("gain of 1.62 points", "Table 2 reports a gain of 16.2 points.") is None
    assert resolve_verbatim_span("improves by 4.58%", "Table 1 improves by 4.58 points.") is None
    ok = resolve_verbatim_span("delta is -1.62 points", "Table 2\n045\ndelta is −1.62 points.")
    assert ok is not None


def test_codex_release_gates_pdms_resnet_fed3r_ip_adapter_and_fairqueue(tmp_path):
    from engine.audit_engine import _attach_manuscript_aliases, comparison_lists
    from engine.claim_extractor import DisputedClaim, Extraction, StudyProfile, table_blocks
    from engine.comparability import compare_paper
    from engine.ethics.neutrality_guard import search_directions
    from engine.retriever import Literature, Passage, deduplicate
    from engine.synthesis import resolve_requested_works

    # 1) ResNet-50 and FedAvg in diagnostic experimental requests are NOT treated as missing paper titles.
    assert requested_works(
        "Compare with a classical end-to-end FL baseline, e.g., training a ResNet-50 on CIFAR100 (using standard FedAvg)."
    ) == []

    # 2) PDM-Closed in baselines is domain-qualified in contrast search, and PDMS microvalve is rejected by lexical gate.
    ext = Extraction(
        profile=StudyProfile(
            tasks=["autonomous driving trajectory planning"],
            datasets=["nuPlan"],
            baselines=["PDM-Closed"],
        ),
        claims=[
            DisputedClaim(
                source="paper_claim",
                dispute_type="missing_baseline",
                quote="Our planner outperforms baselines on nuPlan.",
            )
        ],
    )
    _, contrasts = search_directions(ext, True)
    assert all(q != "PDM-Closed" for q in contrasts)
    assert any("autonomous driving trajectory planning PDM-Closed" in q for q in contrasts)

    pdms = Literature(
        paper_id="openalex:pdms",
        title="A normally closed PDMS (polydimethylsiloxane) microvalve",
        published_date="2000-01-01",
        url="https://example.org/pdms",
        source="OpenAlex",
        passages=[Passage(text="We fabricate a closed PDMS microfluidics channel.")],
    )
    pluto = Literature(
        paper_id="arxiv:2404.14327",
        title="PLUTO: Pushing the Limit of Imitation Learning-based Planning for Autonomous Driving",
        published_date="2024-04-22",
        url="https://arxiv.org/abs/2404.14327",
        source="arXiv",
        passages=[Passage(text="We evaluate closed-loop trajectory planning for autonomous driving on nuPlan.")],
    )
    ranked_map, _ = comparison_lists(ext, [pdms, pluto], "2024-10-01", True, {})
    assert [c.paper_id for c in ranked_map["missing_baseline"]] == ["arxiv:2404.14327"]

    # 3) FairQueue arXiv exact date (2024-10-24) is NOT backdated by a non-arXiv "2024-01-01" year placeholder.
    oa_fair = Literature(
        paper_id="arxiv:2410.18615",
        title="FairQueue: Rethinking Prompt Learning for Fair Text-to-Image Generation",
        published_date="2024-01-01",
        url="https://arxiv.org/abs/2410.18615",
        source="OpenAlex",
        passages=[Passage(text="FairQueue prompt learning.")],
    )
    ax_fair = Literature(
        paper_id="arxiv:2410.18615",
        title="FairQueue: Rethinking Prompt Learning for Fair Text-to-Image Generation",
        published_date="2024-10-24",
        url="https://arxiv.org/abs/2410.18615v1",
        source="arXiv",
        passages=[Passage(text="FairQueue prompt learning.")],
    )
    merged_fair = deduplicate([oa_fair, ax_fair])
    assert len(merged_fair) == 1 and merged_fair[0].published_date == "2024-10-24"

    # 4) Canonical Fed3R alias attachment & IP-Adapter short-name resolution.
    fed_paper_text = "We observe that Fed3R (Fanì et al., 2024) shares second-order statistics."
    fed3r_canonical = Literature(
        paper_id="arxiv:2406.01116",
        title="Accelerating Heterogeneous Federated Learning with Closed-form Classifiers",
        authors=["Eros Fanì", " Barbara Caputo"],
        published_date="2024-06-03",
        url="https://arxiv.org/abs/2406.01116",
        source="arXiv",
        passages=[Passage(text="We propose recursive ridge regression for federated learning.")],
    )
    _attach_manuscript_aliases(fed_paper_text, [fed3r_canonical])
    assert "Fed3R" in fed3r_canonical.aliases

    t2i_profile = StudyProfile(tasks=["personalized text-to-image generation"], methods=["diffusion"])
    ip_adapter = Literature(
        paper_id="arxiv:2308.06721",
        title="IP-Adapter: Text Compatible Image Prompt Adapter for Text-to-Image Diffusion Models",
        published_date="2023-08-13",
        url="https://arxiv.org/abs/2308.06721",
        source="arXiv",
        passages=[Passage(text="IP-Adapter achieves image prompt capability for text-to-image diffusion models.")],
    )
    comp_ip = compare_paper(t2i_profile, ip_adapter, "2024-10-01")
    assert resolve_requested_works(["IP-Adapter"], [comp_ip], {"arxiv:2308.06721": ip_adapter}, t2i_profile) == (
        {"arxiv:2308.06721"},
        [],
    )

    # 5) Table block extraction keeps numeric rows attached to Table caption.
    doc_with_table = (
        "5.2 Ablations\n"
        "Table 3: Scoring horizon ablation on nuPlan.\n"
        "Horizon Val14 Random Hard\n"
        "4s 84.06 85.27 71.19\n"
        "8s 82.68 84.22 70.42\n"
    )
    tbs = table_blocks(doc_with_table)
    assert tbs and "84.06 85.27 71.19" in tbs[0] and "Table 3:" in tbs[0]


def test_recheck_does_not_veto_freshly_verified_supported_verdict(tmp_path):
    paper = "Results\nWe tested the planner across 18 independent urban scenarios and measured 91.5% success."
    review = "The planner was evaluated across 18 independent urban scenarios."
    calls = []

    def reply(req):
        if req.url.host != "api.deepseek.com":
            return httpx.Response(200, json={"data": []}) if "semanticscholar" in req.url.host else httpx.Response(
                200, text='<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
            )
        payload = json.loads(json.loads(req.content)["messages"][1]["content"])
        if "paper" in payload:
            return httpx.Response(200, json={"choices": [{"message": {"content": '{"profile":{},"claims":[]}'}}]})
        calls.append(payload)
        c = payload["claims"][0]
        aid = c["evidence"][0]["anchor_id"]
        if len(calls) == 1:
            # First pass proposes unsubstantiated with an invalid unknown anchor ID -> triggers recheck.
            bad = {
                "assessments": [
                    {
                        "claim_id": c["claim_id"],
                        "verdict": "unsubstantiated",
                        "confidence": 0.7,
                        "findings": [{"clause": review, "basis": "paper_report", "stance": "opposing", "anchor_ids": ["A999"]}],
                        "reasoning": "错误引用。",
                        "recommendation": "复核。",
                    }
                ]
            }
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(bad)}}]})
        good = {
            "assessments": [
                {
                    "claim_id": c["claim_id"],
                    "verdict": "supported",
                    "confidence": 0.91,
                    "findings": [
                        {
                            "clause": review,
                            "basis": "paper_report",
                            "stance": "supporting",
                            "anchor_ids": [aid],
                            "cited_quotes": {aid: "18 independent urban scenarios"},
                        }
                    ],
                    "reasoning": f"{aid} 明确记录了在 18 个独立城市场景上的测试。",
                    "recommendation": "可直接在回复中引用实验章节段落予以确认。",
                }
            ]
        }
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(good)}}]})

    engine = EvidenceAuditEngine(EngineConfig(api_key="test", cache_dir=tmp_path / "cache"), httpx.MockTransport(reply))
    res = engine.run_audit(AuditRequest(paper_text=paper, review_text=review))
    assert len(calls) == 2
    assert res.verdicts[0].verdict == "supported"
    assert res.verdicts[0].confidence == 0.91


def test_word_boundary_quote_clipping_and_citation_focus_excludes_paper_claims():
    from engine.ethics.evidence_locator import resolve_verbatim_span
    from engine.synthesis import _clip_quote

    # Construct a >640 char abstract where index 640 falls inside the word "performance"
    prefix = "A " * 318  # 636 chars
    long_abstract = prefix + "performance improves across zero-shot benchmarks."
    assert long_abstract[636:647] == "performance"
    clipped = _clip_quote(long_abstract, 640)
    assert not clipped.endswith("perf")
    assert resolve_verbatim_span(clipped, long_abstract) == (0, len(clipped))

    # LLM mislabeling a paper_claim as citation_dispute must not leak into citation_dispute-only audits
    paper = "Lotus-G outperforms all other methods on zero-shot depth estimation."
    review = "They should be discussed in particular [Garcia et al., 2024]."
    payload = {
        "profile": {"tasks": ["dense prediction"]},
        "claims": [
            {
                "source": "paper_claim",
                "dispute_type": "citation_dispute",
                "quote": paper,
                "targets": [],
            },
            {
                "source": "reviewer_claim",
                "dispute_type": "citation_dispute",
                "quote": review,
                "targets": ["Garcia et al., 2024", "Stable Diffusion"],
            },
        ],
    }
    client = StructuredClient(
        EngineConfig(api_key="test"),
        httpx.MockTransport(lambda _: httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}]})),
    )
    extracted = extract_claims(paper, review, "citation_dispute", client).value
    assert [c.source for c in extracted.claims] == ["reviewer_claim"]
    assert extracted.claims[0].targets == ["Garcia et al., 2024"]

    # Mixed-case titles starting with a lowercase letter (e.g. nnU-Net) remain extractable while scare-quotes ("prior art") are skipped
    from engine.claim_extractor import requested_works
    from engine.retriever import AcademicRetriever, Literature, Passage, deduplicate

    rw = requested_works('The authors omit "nnU-Net: a self-configuring method" and clarify it is not "prior art".')
    assert rw == ["nnU-Net: a self-configuring method"]

    # Merging a live v2 record with a cached arXiv v1 snapshot replaces passages and URL atomically
    v2 = Literature(
        paper_id="arxiv:2401.00009",
        title="Early Snapshot Paper",
        published_date="2024-01-10",
        url="https://arxiv.org/abs/2401.00009v2",
        source="arXiv",
        passages=[Passage(text="Post-cutoff v2 abstract revision.", available_on="2025-02-01")],
    )
    v1 = Literature(
        paper_id="arxiv:2401.00009",
        title="Early Snapshot Paper",
        published_date="2024-01-10",
        url="https://arxiv.org/abs/2401.00009v1",
        source="arXiv v1",
        passages=[Passage(text="Original pre-cutoff v1 abstract.")],
    )
    merged_v = deduplicate([v2, v1])[0]
    assert merged_v.source == "arXiv v1" and merged_v.url.endswith("v1")
    assert merged_v.passages[0].text == "Original pre-cutoff v1 abstract."

    # Topic search without named_works strictly respects caller's limit=1
    ret = AcademicRetriever(EngineConfig(offline=True))
    assert len(ret.search(["KV cache compression"], limit=1)) == 1



