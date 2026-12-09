"""Table captions must not hide measurements or serve as circular evidence."""

import json
from pathlib import Path

import httpx
import pytest

from engine.claim_extractor import DisputedClaim, StudyProfile
from engine.config import EngineConfig
from engine.deliberation import _is_self_quote, refine_verdicts, submission_evidence
from engine.ethics.evidence_locator import SourceText, ground_verdicts
from engine.llm_client import StructuredClient
from engine.synthesis import EvidenceBook, assess_claim


CLAIM = "Our method achieves the best quality and diversity automatic metrics across 12 scenarios."
ROWS = "Model FID CLIP-I DINO\nDreamBooth 234.90 0.79 0.46\nOurs 215.15 0.84 0.50\n"


@pytest.mark.parametrize("caption_first", [True, False])
def test_repeated_caption_keeps_verbatim_table_rows(caption_first):
    caption = "Table 1. " + CLAIM.replace("automatic", "auto-\nmatic") + "\n"
    paper = caption + ROWS if caption_first else ROWS + caption
    claim = DisputedClaim(source="paper_claim", dispute_type="missing_baseline", quote=CLAIM)
    book = EvidenceBook(sources={("target_paper", "Paper"): SourceText(paper, paper)})
    ids = submission_evidence(claim, paper, "Paper", book)
    assert ids
    assert any(ROWS.strip() in a.quote for a in book.anchors)
    assert all(not _is_self_quote(CLAIM, a.quote) for a in book.anchors)
    _, located, _ = ground_verdicts([], book.anchors, book.sources, True)
    assert len(located) == len(book.anchors)
    assert all(a.char_span is not None and a.quote == paper[slice(*a.char_span)] for a in located)


@pytest.mark.parametrize("paper", [CLAIM, "Table 1. " + CLAIM])
def test_caption_alone_cannot_supply_independent_evidence(paper):
    claim = DisputedClaim(source="paper_claim", dispute_type="missing_baseline", quote=CLAIM)
    book = EvidenceBook()
    assert submission_evidence(claim, paper, "Paper", book) == []


def test_dreamdistribution_table_can_ground_partial_support(tmp_path):
    case_path = Path(__file__).resolve().parents[2] / "data/cases/case_01_dreamdistribution_overclaim.json"
    case = json.loads(case_path.read_text())
    paper, title = case["paper_excerpt"], case["title"]
    claim = DisputedClaim(source="paper_claim", dispute_type="missing_baseline", quote=CLAIM)
    book = EvidenceBook(sources={("target_paper", title): SourceText(paper, paper)})
    verdict, context = assess_claim(1, claim, StudyProfile(), title, {}, [], book, [], {})
    verdicts, anchors, _ = ground_verdicts([verdict], book.anchors, book.sources, True)
    assert verdicts[0].verdict == "unsubstantiated"  # Data selection alone does not decide the claim.
    calls = []

    def reply(request):
        payload = json.loads(json.loads(request.content)["messages"][1]["content"])
        calls.append(payload)
        entry, = payload["claims"]
        table = next(a for a in entry["evidence"] if "215.1572.65" in a["quote"])
        assert "234.9071.87" in table["quote"] and "0.840.03" in table["quote"]
        assert all(not _is_self_quote(CLAIM, a["quote"]) for a in entry["evidence"])
        result = {"assessments": [{
            "claim_id": entry["claim_id"], "verdict": "partially_supported", "confidence": 0.8,
            "findings": [{"clause": "best quality and diversity automatic metrics",
                          "basis": "paper_report", "stance": "supporting", "anchor_ids": [table["anchor_id"]]}],
            "reasoning": "表中数据支持已测方法范围内的指标优势，不能据此确认未测方法或统计显著性。",
            "recommendation": "限定比较范围，并核对各指标及统计不确定性。",
        }]}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(result)}}]})

    client = StructuredClient(EngineConfig(api_key="test", cache_dir=tmp_path), httpx.MockTransport(reply))
    completions = refine_verdicts(client, verdicts, anchors, {"C1": context}, "2024-10-01")
    verdicts, anchors, downgraded = ground_verdicts(verdicts, anchors, book.sources, True)
    assert len(calls) == 1 and completions[0].used_model
    assert verdicts[0].verdict == "partially_supported" and verdicts[0].supporting_anchor_ids
    assert downgraded == 0
    table = next(a for a in anchors if a.anchor_id in verdicts[0].supporting_anchor_ids)
    assert table.page == 6 and table.char_span is not None
    assert table.quote == paper[slice(*table.char_span)]
    assert "DreamBooth" in table.quote and "215.1572.65" in table.quote
