import json

import httpx
import pytest

from contracts.schemas import AuditRequest
from engine import EvidenceAuditEngine
from engine.claim_extractor import StudyProfile
from engine.comparability import compare_paper
from engine.config import EngineConfig
from engine.deliberation import Assessment, CheckedAssessment
from engine.retriever import Literature, Passage
from engine.synthesis import resolve_requested_works


def online_audit(tmp_path, paper, review, assess, kind="missing_baseline"):
    calls = []

    def reply(req):
        if req.url.host != "api.deepseek.com":
            return httpx.Response(429)
        data = json.loads(json.loads(req.content)["messages"][1]["content"])
        if "submission_cutoff" in data:
            calls.append(data)
            claims = [c for c in data["claims"] if c["speaker"] == "reviewer_claim"]
            result = {"assessments": [assess(c) for c in claims]}
        else:
            result = {"profile": {}, "claims": []}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(result)}}]})

    engine = EvidenceAuditEngine(EngineConfig(api_key="test", cache_dir=tmp_path), httpx.MockTransport(reply))
    result = engine.run_audit(AuditRequest(paper_text=paper, review_text=review, dispute_type=kind))
    return next(v for v in result.verdicts if v.source == "reviewer_claim"), result, calls


def opinion(c, verdict, stance, ids, clause=None, basis="paper_report"):
    return {"claim_id": c["claim_id"], "verdict": verdict, "confidence": 0.89,
            "findings": [{"clause": clause or c["claim"], "basis": basis, "stance": stance, "anchor_ids": ids}],
            "reasoning": "根据论文记录核对了测试配置。", "recommendation": "查验测试协议和原始测量。"}


@pytest.mark.parametrize(("value", "label", "stance"), [(18, "supported", "supporting"), (4, "unsubstantiated", "opposing")])
def test_reviewer_report_can_be_confirmed_or_rebutted_without_public_hits(tmp_path, value, label, stance):
    review = "The robot was evaluated on eighteen independent buildings."
    paper = f"We evaluated the robot in {value} buildings. The robot navigates indoor environments."
    def assess(c):
        assert c["claim"] == review and all(a["source_type"] == "target_paper" for a in c["evidence"])
        return opinion(c, label, stance, [next(a["anchor_id"] for a in c["evidence"] if str(value) in a["quote"])])
    v, result, calls = online_audit(tmp_path, paper, review, assess)
    assert calls and v.verdict == label
    ids = v.supporting_anchor_ids + v.opposing_anchor_ids
    assert len(ids) == 1
    source = next(a for a in result.evidence_anchors if a.anchor_id == ids[0])
    assert source.stance == stance and source.quote == paper[slice(*source.char_span)]


def test_paper_can_ground_one_clause_without_deciding_an_unseen_work(tmp_path):
    review = 'Only two conditions were tested. Please cite "Other Unknown Paper".'
    paper = "We tested exactly two conditions, dry and wet."
    def assess(c):
        return opinion(c, "partially_supported", "supporting", [c["evidence"][0]["anchor_id"]],
                       clause="Only two conditions were tested.", basis="experimental_scope")
    v, _, _ = online_audit(tmp_path, paper, review, assess, "citation_dispute")
    assert v.verdict == "partially_supported" and len(v.supporting_anchor_ids) == 1


@pytest.mark.parametrize("invalid", ["review_id", "unknown_id", "invented_clause", "unexamined_work", "paper_as_literature"])
def test_unverified_evidence_cannot_unlock_a_verdict(tmp_path, invalid):
    paper = "Our method is a framework for indoor navigation."
    review = 'Please cite "Missing Work".'
    def assess(c):
        ids = [c["evidence"][0]["anchor_id"]]
        if invalid == "unknown_id":
            ids = ["unknown"]
        if invalid == "review_id":
            ids = ["A1"]  # This input has no conditions. A1 holds the review, excluded from the payload.
        return opinion(c, "supported", "supporting", ids, clause="invented" if invalid == "invented_clause" else None,
                       basis="external_work" if invalid == "paper_as_literature" else "experimental_scope")
    v, _, _ = online_audit(tmp_path, paper, review, assess, "citation_dispute")
    assert v.verdict == "unsubstantiated" and v.confidence <= 0.35
    assert not v.supporting_anchor_ids and not v.opposing_anchor_ids and v.requires_human_verification


def test_offline_exact_measurement_requires_independent_text(tmp_path):
    engine = EvidenceAuditEngine(EngineConfig(offline=True, cache_dir=tmp_path))
    review = "We measured a latency of 7 ms."
    def audit(paper):
        return engine.run_audit(AuditRequest(paper_text=paper, review_text=review, dispute_type="missing_baseline"))
    same = audit(f"Results\n{review}")
    assert same.verdicts[0].verdict == "supported" and same.verdicts[0].supporting_anchor_ids
    for missing in ("We discuss latency in robotic systems.", ""):
        v = audit(missing).verdicts[0]
        assert v.verdict == "unsubstantiated" and not v.opposing_anchor_ids and v.confidence <= 0.35


@pytest.mark.parametrize(("reason", "label"), [
    ("A2 报告了这批机器人在室内的测量，支持“样机在十二个房间通过测试”的转述。", "supported"),
    ('论文原文写道：“样机在二十个房间通过测试”。', "unsubstantiated"),
    ('The paper says "tested in twenty different rooms".', "unsubstantiated"),
    ("A999 给出了测量结果。", "unsubstantiated"),
])
def test_translated_explanation_and_literal_quotes_have_distinct_checks(tmp_path, reason, label):
    review = "The robots passed the test in twelve rooms."
    def assess(c):
        result = opinion(c, "supported", "supporting", [c["evidence"][0]["anchor_id"]])
        result["reasoning"] = reason
        return result
    v, _, _ = online_audit(tmp_path, "All robots passed in 12 rooms.", review, assess)
    assert v.verdict == label


def test_shared_acronym_needs_identifying_evidence_before_dates_are_used():
    profile = StudyProfile(tasks=["path planning"])
    def work(pid, title, task, date):
        return Literature(paper_id=pid, title=title, published_date=date, url=f"https://example.org/{pid}",
                          source="arXiv", profile=StudyProfile(tasks=[task]), passages=[Passage(text=task)])
    unrelated = work("new", "ABZ: Relational algebra", "relational algebra", "2026-01-01")
    relevant = work("prior", "ABZ: Paths in maps", "path planning", "2022-01-01")
    works = {p.paper_id: p for p in (unrelated, relevant)}
    ranked = [compare_paper(profile, p, "2024-10-01") for p in works.values()]
    assert resolve_requested_works(["ABZ"], ranked[:1], works) == (set(), ["ABZ"])
    assert resolve_requested_works(["ABZ"], ranked, works) == ({"prior"}, [])
    assert resolve_requested_works([unrelated.title], ranked, works) == ({"new"}, [])


@pytest.mark.parametrize("correct_quote", [True, False])
def test_partial_recovery_requires_an_independently_verified_clause_and_excerpt(tmp_path, correct_quote):
    paper = "We tested precisely three robots indoors."
    review = 'The indoor test used three robots. Please cite "Unseen Motion Paper".'
    calls = []
    def assess(c):
        anchor = c["evidence"][0]["anchor_id"]
        item = opinion(c, "partially_supported", "supporting", [anchor], clause="The indoor test used three robots.")
        if "verification_issue" not in c:
            item["findings"].append({"clause": 'Please cite "Unseen Motion Paper".', "basis": "external_work",
                                     "stance": "opposing", "anchor_ids": [anchor]})
        else:
            item["findings"][0]["cited_quotes"] = {anchor: paper if correct_quote else "We tested thirty robots."}
        calls.append(c)
        return item
    v, result, _ = online_audit(tmp_path, paper, review, assess, "citation_dispute")
    assert len(calls) == 2 and "verification_issue" in calls[-1]
    if correct_quote:
        assert v.verdict == "partially_supported" and len(v.supporting_anchor_ids) == 1 and not v.opposing_anchor_ids
        assert next(a for a in result.evidence_anchors if a.anchor_id == v.supporting_anchor_ids[0]).quote == paper
    else:
        assert v.verdict == "unsubstantiated" and not v.supporting_anchor_ids and v.confidence <= 0.35


@pytest.mark.parametrize(("paper", "label"), [
    ("The encoder uses spatial filters at each layer.", "partially_supported"),
    ("The encoder never uses spatial filters at each layer.", "unsubstantiated"),
])
def test_checked_independent_subclaim_survives_unverifiable_priority(tmp_path, paper, label):
    review = "The authors claim the first system using spatial filters."
    def assess(c):
        anchor = c["evidence"][0]["anchor_id"]
        item = opinion(c, "partially_supported", "supporting", [anchor], clause="using spatial filters")
        item["findings"].append({"clause": "the first system", "basis": "external_work", "stance": "opposing",
                                 "anchor_ids": [anchor]})
        if "verification_issue" in c:
            for f in item["findings"]:
                f["cited_quotes"] = {anchor: "spatial filters at each layer"}
        return item
    v, _, _ = online_audit(tmp_path, paper, review, assess, "citation_dispute")
    assert v.verdict == label
    if label == "partially_supported":
        assert "using spatial filters" in v.reasoning and not v.opposing_anchor_ids


def test_one_concurrent_work_cannot_discredit_a_separate_unresolved_comparison():
    from engine.claim_extractor import DisputedClaim
    from engine.ethics.evidence_locator import SourceText
    from engine.synthesis import EvidenceBook, assess_claim

    title = "Target paper"
    raw = "Task: robot navigation."
    profile = StudyProfile(tasks=["robot navigation"])
    review = 'Please compare with "Navigation First" and "Navigation Second".'
    works = {}
    for name, date in (("Navigation First", "2022-03-01"), ("Navigation Second", "2024-09-01")):
        works[name] = Literature(paper_id=name, title=name, published_date=date, url=f"https://example.org/{name}",
                                 source="public", profile=profile, passages=[Passage(text="We study robot navigation.")])
    claim = DisputedClaim(source="reviewer_claim", dispute_type="missing_baseline", quote=review, targets=list(works))
    book = EvidenceBook(sources={("target_paper", title): SourceText(raw, raw)})
    ranked = [compare_paper(profile, p, "2024-10-01") for p in works.values()]
    verdict, _ = assess_claim(1, claim, profile, title, works, ranked, book, [], {})
    assert verdict.verdict == "unsubstantiated" and verdict.confidence <= 0.35
    assert "整项要求" in verdict.reasoning


def test_model_and_recheck_schemas_exclude_abstention():
    for schema in (Assessment, CheckedAssessment):
        assert set(schema.model_json_schema()["properties"]["verdict"]["enum"]) == {
            "supported", "partially_supported", "unsubstantiated"}


def test_evidence_gap_is_not_a_factual_rebuttal(tmp_path):
    def assess(c):
        return {"claim_id": c["claim_id"], "verdict": "unsubstantiated", "confidence": 0.99,
                "findings": [], "evidence_gap": "baseline_list", "reasoning": "模型声称作者伪造数据。",
                "recommendation": "请按模型判断处理。"}
    v, result, calls = online_audit(tmp_path, "We built a robot.", 'The comparison omits "RiverNav".', assess)
    assert len(calls) == 1 and result.status == "completed"
    assert v.verdict == "unsubstantiated" and v.confidence <= 0.35 and v.requires_human_verification
    assert "RiverNav" in v.reasoning and "伪造" not in v.reasoning and "基线清单" in v.recommendation
    assert not v.supporting_anchor_ids and not v.opposing_anchor_ids and result.ethics_report.requires_human_review


@pytest.mark.parametrize("duplicate", [False, True])
def test_omitted_or_duplicate_model_decisions_are_rechecked(tmp_path, duplicate):
    calls = []
    def reply(req):
        if req.url.host != "api.deepseek.com":
            return httpx.Response(429)
        data = json.loads(json.loads(req.content)["messages"][1]["content"])
        if "submission_cutoff" in data:
            calls.append(data)
            reply_items = []
            if duplicate:
                item = {"claim_id": data["claims"][0]["claim_id"], "verdict": "unsubstantiated", "findings": [],
                        "evidence_gap": "public_date", "confidence": 0.2, "reasoning": "日期待查。", "recommendation": "核对日期。"}
                reply_items = [item, item]
            value = {"assessments": reply_items}
        else:
            value = {"profile": {}, "claims": []}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(value)}}]})
    engine = EvidenceAuditEngine(EngineConfig(api_key="test", cache_dir=tmp_path), httpx.MockTransport(reply))
    review = "The accuracy result generalizes to every building."
    result = engine.run_audit(AuditRequest(paper_text="A small robot was tested indoors.", review_text=review))
    assert len(calls) == 2 and "verification_issue" in calls[1]["claims"][0]
    assert result.status == "completed" and [v.original_statement for v in result.verdicts] == [review]
    v = result.verdicts[0]
    assert v.verdict == "unsubstantiated" and v.confidence <= 0.35 and not v.opposing_anchor_ids
    assert "公开版本的日期" not in v.recommendation


def test_repeated_legacy_model_abstention_still_returns_a_decision(tmp_path):
    def assess(c):
        return {"claim_id": c["claim_id"], "verdict": "abstained_insufficient_evidence", "findings": [],
                "reasoning": "证据不足。", "recommendation": "查阅原文。", "confidence": 0.98}
    v, result, _ = online_audit(tmp_path, "The robot has four wheels.", "The robot cuts latency in half.", assess)
    assert "local-rules" in result.model_name and v.verdict == "unsubstantiated" and v.confidence <= 0.35
    assert result.status == "completed" and not v.opposing_anchor_ids
