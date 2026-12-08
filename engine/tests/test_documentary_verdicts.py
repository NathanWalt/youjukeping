import json

import httpx
import pytest

from contracts.schemas import AuditRequest
from engine import EvidenceAuditEngine
from engine.config import EngineConfig
from engine.deliberation import ABSTAIN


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
