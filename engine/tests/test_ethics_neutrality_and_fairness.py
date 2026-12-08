from contracts.schemas import ClaimVerdict, EvidenceAnchor
from engine.claim_extractor import extract_local
from engine.comparability import compare_paper
from engine.config import EngineConfig
from engine.ethics.fairness_reranker import rerank
from engine.ethics.neutrality_guard import balance, neutralize, search_directions
from engine.retriever import AcademicRetriever


def test_two_real_search_directions_and_grounded_counts():
    x = extract_local("Task: KV cache compression. Protocol: training-free. We outperform baselines.",
                      "Missing comparison with SnapKV.", "comprehensive")
    primary, contrasts = search_directions(x, True)
    assert primary and contrasts and not set(primary) & set(contrasts)
    assert not search_directions(x, False)[1]
    anchors = [EvidenceAnchor(anchor_id=i, source_type="external_literature", title=i, venue_or_source="arXiv",
                              quote="found", char_span=(0, 5)) for i in ("a", "b")]
    v = ClaimVerdict(claim_id="1", source="paper_claim", original_statement="claim",
                     dispute_type="missing_baseline", verdict="partially_supported", confidence=0.6,
                     reasoning=neutralize("An idiotic omission"), recommendation="Check the comparison.",
                     supporting_anchor_ids=["a", "a", "absent"], opposing_anchor_ids=["b"])
    report = balance([v], anchors, True)
    assert report.neutral_tone_verified and (report.supporting_evidence_count, report.opposing_evidence_count) == (1, 1)


def test_fair_order_uses_only_content():
    seed = AcademicRetriever(EngineConfig()).seed
    papers = [compare_paper(seed[0].profile, p, "2024-10-01") for p in seed]
    original, off = rerank(papers, False, "2024-10-01")
    fair, on = rerank(papers, True, "2024-10-01")
    assert original[0].paper_id != fair[0].paper_id == seed[0].paper_id
    assert on.promoted_new_or_low_citation_count >= 1 and not off.applied
    assert all(p.authors_display == "已隐藏作者署名" for p in fair)
    assert original[0].authors_display != fair[0].authors_display and off.rank_changes_count == 0
    for p in papers:
        p.citation_count = 9999999 if p == papers[-1] else 1
        p.authors_display = "Famous Lab"
    assert [p.paper_id for p in rerank(papers, True, "2024-10-01")[0]] == [p.paper_id for p in fair]
