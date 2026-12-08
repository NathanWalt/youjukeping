"""Resolve anchors against identified sources, returning offsets into the original input."""

from dataclasses import dataclass
import re

from contracts.schemas import ClaimVerdict, EvidenceAnchor
from engine.claim_extractor import HEADING


@dataclass(frozen=True)
class SourceText:
    original: str
    safe: str
    section: str | None = None
    page: int | None = None


def source_key(anchor: EvidenceAnchor):
    return anchor.source_type, anchor.url if anchor.source_type == "external_literature" else anchor.title


def locate(anchor: EvidenceAnchor, source: SourceText) -> EvidenceAnchor | None:
    quote = anchor.quote.strip()
    if not quote:
        return None
    start = source.safe.find(quote)
    if start >= 0:
        end = start + len(quote)
    else:
        # Only whitespace may differ (PDF soft wraps). Return the *original* substring.
        pattern = r"\s+".join(re.escape(word) for word in quote.split())
        match = re.search(pattern, source.safe)
        if not match:
            return None
        start, end = match.span()
    if source.original[start:end] != source.safe[start:end]:
        return None
    before = source.safe[:start]
    page = source.page
    markers = list(re.finditer(r"(?im)^\s*(?:\[?page\s+(\d+)\]?|第\s*(\d+)\s*页)\s*$", before))
    if markers:
        last = markers[-1]
        page = int(last[1] or last[2]) + before[last.end():].count("\f")
    elif "\f" in source.safe:
        page = before.count("\f") + 1
    section = source.section
    if not section:
        section = next((line.strip("# ") for line in reversed(before.splitlines())
                        if HEADING.fullmatch(line)), None)
    return anchor.model_copy(update={"quote": source.original[start:end], "char_span": (start, end),
                                     "section": section, "page": page})


def ground_verdicts(verdicts: list[ClaimVerdict], anchors: list[EvidenceAnchor],
                    sources: dict, strict: bool):
    verified = {}
    for anchor in anchors:
        source = sources.get(source_key(anchor))
        if source and anchor.anchor_id not in verified:
            resolved = locate(anchor, source)
            if resolved:
                verified[anchor.anchor_id] = resolved
    results, downgraded = [], 0
    for verdict in verdicts:
        item = verdict.model_copy(deep=True)
        item.supporting_anchor_ids = [a for a in item.supporting_anchor_ids if a in verified]
        item.opposing_anchor_ids = [a for a in item.opposing_anchor_ids if a in verified]
        for paper in item.compared_papers:
            for dim in paper.dimensions:
                dim.evidence_anchor_ids = [a for a in dim.evidence_anchor_ids if a in verified]
        if strict:
            # Positive judgments require a verified supporting passage. A factual rebuttal
            # requires a verified opposing passage. Lack of proof has no invented opposition.
            needs_support = item.verdict in {"supported", "partially_supported"}
            lost_rebuttal = item.verdict == "unsubstantiated" and not item.opposing_anchor_ids and (
                bool(verdict.opposing_anchor_ids) or item.confidence > 0.35)
            if (needs_support and not item.supporting_anchor_ids) or lost_rebuttal:
                downgraded += 1
                item.verdict = "unsubstantiated"
                item.confidence = min(item.confidence, 0.35)
                item.reasoning = "该判断所需的原文证据未能定位，现有材料不足以证实这项主张。"
                item.recommendation = "请提供相关原文、实验表或指定文献，人工核对这项判断。"
        results.append(item)
    return results, list(verified.values()), downgraded
