import json

import httpx
import pytest

from contracts.schemas import AuditRequest
from engine import EvidenceAuditEngine
from engine.claim_extractor import StudyProfile
from engine.comparability import compare_paper
from engine.config import EngineConfig
from engine.deliberation import ABSTAIN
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
    assert v.verdict == ABSTAIN and not v.supporting_anchor_ids


def test_offline_exact_measurement_requires_independent_text(tmp_path):
    engine = EvidenceAuditEngine(EngineConfig(offline=True, cache_dir=tmp_path))
    review = "We measured a latency of 7 ms."
    def audit(paper):
        return engine.run_audit(AuditRequest(paper_text=paper, review_text=review, dispute_type="missing_baseline"))
    same = audit(f"Results\n{review}")
    assert same.verdicts[0].verdict == "supported" and same.verdicts[0].supporting_anchor_ids
    assert audit("We discuss latency in robotic systems.").verdicts[0].verdict == ABSTAIN
    assert audit("").verdicts[0].verdict == ABSTAIN


@pytest.mark.parametrize(("reason", "label"), [
    ("A2 报告了这批机器人在室内的测量，支持“样机在十二个房间通过测试”的转述。", "supported"),
    ('论文原文写道：“样机在二十个房间通过测试”。', ABSTAIN),
    ('The paper says "tested in twenty different rooms".', ABSTAIN),
    ("A999 给出了测量结果。", ABSTAIN),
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
        assert v.verdict == ABSTAIN and not v.supporting_anchor_ids


@pytest.mark.parametrize(("paper", "label"), [
    ("The encoder uses spatial filters at each layer.", "partially_supported"),
    ("The encoder never uses spatial filters at each layer.", ABSTAIN),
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
    if label != ABSTAIN:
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
    assert verdict.verdict == ABSTAIN
