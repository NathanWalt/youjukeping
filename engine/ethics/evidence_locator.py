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
        if strict and not (item.supporting_anchor_ids or item.opposing_anchor_ids):
            if item.verdict != "abstained_insufficient_evidence":
                downgraded += 1
                item.reasoning = "尚无可定位的原文证据足以判定该主张。"
                item.recommendation = "请提供被比较文献及相关实验段落，再核查该争议。"
            item.verdict = "abstained_insufficient_evidence"
            item.confidence = min(item.confidence, 0.35)
        results.append(item)
    return results, list(verified.values()), downgraded
