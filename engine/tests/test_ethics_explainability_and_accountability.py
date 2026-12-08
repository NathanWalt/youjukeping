from contracts.schemas import (ClaimVerdict, EvidenceAnchor, FairnessRerankReport, NeutralityBalanceReport,
                               PrivacyCheckResult, PromptInjectionAlert)
from engine.ethics.accountability import accountability
from engine.ethics.evidence_locator import SourceText, ground_verdicts, locate, source_key


def anchor(quote):
    return EvidenceAnchor(anchor_id="a", source_type="target_paper", title="Paper", venue_or_source="submission",
                          quote=quote, page=87, section="invented")


def claim():
    return ClaimVerdict(claim_id="c", source="paper_claim", original_statement="Best model.",
                        dispute_type="missing_baseline", verdict="supported", confidence=0.70,
                        reasoning="a reason", recommendation="check", supporting_anchor_ids=["a"])


def test_verbatim_pdf_wrap_and_real_page():
    raw = "Intro\f[Page 2]\nSection 4 Experiments\nThe shared\n  metric is F1."
    a = locate(anchor("The shared metric is F1."), SourceText(raw, raw))
    assert a and a.quote == raw[slice(*a.char_span)] == "The shared\n  metric is F1."
    assert a.page == 2 and a.section == "Section 4 Experiments"
    assert locate(anchor("shared fabricated metric"), SourceText(raw, raw)) is None
    assert locate(anchor("private text"), SourceText("private text", "       text")) is None


def test_forged_or_wrong_source_downgraded():
    a = anchor("nonexistent result")
    sources = {source_key(a): SourceText("real method", "real method")}
    checked, anchors, downgraded = ground_verdicts([claim()], [a], sources, True)
    assert not anchors and downgraded == 1
    assert checked[0].verdict == "unsubstantiated" and checked[0].confidence <= 0.35
    assert not checked[0].supporting_anchor_ids and not checked[0].opposing_anchor_ids
    assert ground_verdicts([claim()], [a], sources, False)[0][0].verdict == "supported"


def test_an_opposing_anchor_alone_cannot_validate_a_positive_verdict():
    v = claim().model_copy(update={"supporting_anchor_ids": ["missing"], "opposing_anchor_ids": ["a"]})
    a = anchor("actual comparison")
    checked, _, count = ground_verdicts([v], [a], {source_key(a): SourceText(a.quote, a.quote)}, True)
    assert count == 1 and checked[0].verdict == "unsubstantiated" and checked[0].confidence <= 0.35
    assert not checked[0].supporting_anchor_ids and checked[0].opposing_anchor_ids == ["a"]


def test_low_confidence_and_toggle():
    neutral = NeutralityBalanceReport(bidirectional_search_executed=False, supporting_evidence_count=1,
                                      opposing_evidence_count=0, neutral_tone_verified=True, summary="")
    fair = FairnessRerankReport(applied=False, rank_changes_count=0, promoted_new_or_low_citation_count=0, explanation="")
    privacy = PrivacyCheckResult(passed=True, deanonymization_blocked=False, redacted_items_count=0, metadata_stripped=False)
    verdicts = [claim()]
    args = (verdicts, neutral, fair, privacy, PromptInjectionAlert(detected=False), 1, 0)
    report = accountability(*args, True)
    assert report.requires_human_review and verdicts[0].requires_human_verification
    assert "0.85" in report.human_review_reason and report.assistant_disclaimer
    assert not accountability(*args, False).requires_human_review and not verdicts[0].requires_human_verification
