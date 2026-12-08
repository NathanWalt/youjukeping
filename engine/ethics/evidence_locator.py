"""Resolve anchors against identified sources, returning offsets into the original input."""

from dataclasses import dataclass, field
import re
import unicodedata

from contracts.schemas import ClaimVerdict, EvidenceAnchor
from engine.claim_extractor import HEADING


_PDF_NOISE_PATTERNS = (
    re.compile(
        r"(?im)^[ \t]*(?:\[?page\s+\d+\]?|第\s*\d+\s*页|\d{3}|"
        r"under review as a conference paper at [^\n]+|"
        r"published as a conference paper at [^\n]+|"
        r"preprint\.?[ \t]*under review\.?)[ \t]*(?:\r?\n|$)"
    ),
    re.compile(r"(?m)^[ \t]*\d{3}[ \t]+(?=[A-Za-z(\[\"“])"),
)
_UNICODE_MINUS = {"-", "\u2212", "\u2013", "\u2010", "\u2011"}


@dataclass(frozen=True)
class SourceText:
    original: str
    safe: str
    section: str | None = None
    page: int | None = None
    _stream_cache: dict = field(default_factory=dict, repr=False, compare=False, hash=False)


def source_key(anchor: EvidenceAnchor):
    return anchor.source_type, anchor.url if anchor.source_type == "external_literature" else anchor.title


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or "\u4e00" <= ch <= "\u9fff"


def _ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _extend_combining(text: str, end: int) -> int:
    while end < len(text) and unicodedata.combining(text[end]):
        end += 1
    return end


def _has_clean_boundaries(text: str, start: int, end: int, skip: bytes | None = None) -> bool:
    if start < end:
        if _ascii_alnum(text[start]) and start > 0 and not (skip and skip[start - 1]) and _ascii_alnum(text[start - 1]):
            return False
        if _ascii_alnum(text[end - 1]) and end < len(text) and not (skip and skip[end]) and _ascii_alnum(text[end]):
            return False
        # Prevent matching an unsigned number immediately after a minus/plus sign or decimal point (e.g. "1.62" in "-1.62" or "11.62").
        if text[start].isdigit() and start > 0 and text[start - 1] in {"+", "-", "\u2212", "."}:
            return False
        if text[end - 1].isdigit() and end < len(text):
            if text[end] == "%":
                return False
            if text[end] == "." and end + 1 < len(text) and text[end + 1].isdigit():
                return False
    return True


def _build_stream(text: str, mask_pdf_noise: bool = True) -> tuple[str, tuple[int, ...], bytes]:
    n = len(text)
    skip = bytearray(n)
    if mask_pdf_noise:
        for pattern in _PDF_NOISE_PATTERNS:
            for match in pattern.finditer(text):
                start, end = match.span()
                skip[start:end] = b"\x01" * (end - start)
    chars: list[str] = []
    indices: list[int] = []
    for idx, ch in enumerate(text):
        if skip[idx]:
            continue
        if _is_word_char(ch):
            if ch.isalpha() and not ("\u4e00" <= ch <= "\u9fff"):
                norm_ch = unicodedata.normalize("NFD", ch.replace("\u0131", "i").replace("\u0142", "l"))
                for c in norm_ch:
                    if unicodedata.combining(c) or not _is_word_char(c):
                        continue
                    for folded in c.casefold():
                        chars.append(folded)
                        indices.append(idx)
            else:
                for folded in ch.casefold():
                    chars.append(folded)
                    indices.append(idx)
        elif ch in {"+", *_UNICODE_MINUS}:
            # Preserve numeric polarity when immediately preceding a digit.
            nxt = idx + 1
            if nxt < n and not skip[nxt] and text[nxt].isdigit():
                prev = idx - 1
                if prev < 0 or skip[prev] or not _ascii_alnum(text[prev]):
                    chars.append("+" if ch == "+" else "-")
                    indices.append(idx)
        elif ch == ".":
            if 0 < idx < n - 1 and text[idx - 1].isdigit() and text[idx + 1].isdigit():
                chars.append(".")
                indices.append(idx)
        elif ch == "%":
            if idx > 0 and text[idx - 1].isdigit():
                chars.append("%")
                indices.append(idx)
    return "".join(chars), tuple(indices), bytes(skip)


def resolve_verbatim_span(
    quote: str,
    safe_text: str,
    *,
    _cache: dict | None = None,
) -> tuple[int, int] | None:
    cleaned = quote.strip()
    if not cleaned or not safe_text:
        return None
    pos = 0
    while True:
        start = safe_text.find(cleaned, pos)
        if start < 0:
            break
        end = _extend_combining(safe_text, start + len(cleaned))
        if _has_clean_boundaries(safe_text, start, end):
            return start, end
        pos = start + 1
    parts = cleaned.split()
    if parts:
        pattern = r"\s+".join(re.escape(word) for word in parts)
        for match in re.finditer(pattern, safe_text):
            s_idx, raw_end = match.span()
            e_idx = _extend_combining(safe_text, raw_end)
            if _has_clean_boundaries(safe_text, s_idx, e_idx):
                return s_idx, e_idx
    quote_stream, _, _ = _build_stream(cleaned, mask_pdf_noise=False)
    if len(quote_stream) < 8:
        return None
    if _cache is not None and "stream" in _cache:
        stream_str, stream_indices, skip = _cache["stream"]
    else:
        stream_str, stream_indices, skip = _build_stream(safe_text, mask_pdf_noise=True)
        if _cache is not None:
            _cache["stream"] = (stream_str, stream_indices, skip)
    search_from = 0
    while True:
        pos = stream_str.find(quote_stream, search_from)
        if pos < 0:
            return None
        s_idx = stream_indices[pos]
        last_tok = stream_indices[pos + len(quote_stream) - 1]
        e_idx = _extend_combining(safe_text, last_tok + 1)
        if _has_clean_boundaries(safe_text, s_idx, e_idx, skip) and (e_idx - s_idx) <= len(cleaned) * 3 + 360:
            if cleaned[0] in "\"'“‘《([{" and s_idx > 0 and safe_text[s_idx - 1] == cleaned[0]:
                s_idx -= 1
            tail = cleaned[-3:]
            base_end = e_idx
            while (
                e_idx < len(safe_text)
                and (e_idx - base_end) <= 2
                and safe_text[e_idx] in ".!?;:,)\"'”’》]}"
                and safe_text[e_idx] in tail
            ):
                e_idx += 1
            return s_idx, e_idx
        search_from = pos + 1


def locate(anchor: EvidenceAnchor, source: SourceText) -> EvidenceAnchor | None:
    span = resolve_verbatim_span(anchor.quote, source.safe, _cache=source._stream_cache)
    if span is None:
        return None
    start, end = span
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
