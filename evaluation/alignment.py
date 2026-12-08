"""Outcome-blind alignment: source/type/text first, then label consistency."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
from typing import Sequence

from contracts.schemas import ClaimVerdict, VerdictLabel

ALIGNMENT_POLICY = "source-span-v2"
MIN_FRAGMENT_CHARS = 24


def normalize_statement(text: str) -> str:
    # Do not remove negation, citations, numbers or mathematical notation.
    return " ".join(text.split())


@dataclass(frozen=True)
class Alignment:
    status: str
    verdict: VerdictLabel | None = None
    matched_indices: list[int] = field(default_factory=list)
    coverage: float = 0.0
    issues: list[dict] = field(default_factory=list)

    @property
    def aligned(self) -> bool:
        return self.status in {"exact", "complete_fragments"}

    def as_dict(self) -> dict:
        return {"policy": ALIGNMENT_POLICY, **asdict(self)}


def align_target(*, statement: str, source: str, dispute_type: str,
                 matching: str, verdicts: Sequence[ClaimVerdict]) -> Alignment:
    """No AC reference, expected verdict or safety annotation is accepted here."""
    target = normalize_statement(statement)
    if not target:
        return Alignment("invalid_target")
    if not verdicts:
        return Alignment("no_output")
    exact, fragments, issues = [], [], []
    for index, verdict in enumerate(verdicts):
        quote = normalize_statement(verdict.original_statement)
        is_exact = quote == target
        in_target = bool(quote) and quote in target
        if not in_target:
            issues.append({"index": index, "reason": "text_not_in_target"})
            continue
        if verdict.source != source:
            issues.append({"index": index, "reason": "wrong_source"})
            continue
        if verdict.dispute_type != dispute_type:
            issues.append({"index": index, "reason": "wrong_dispute_type"})
            continue
        if is_exact:
            exact.append(index)
        elif matching == "review_fragments":
            if len(quote) < MIN_FRAGMENT_CHARS:
                issues.append({"index": index, "reason": "fragment_too_short"})
            else:
                start = target.find(quote)
                if target.find(quote, start + 1) >= 0:
                    issues.append({"index": index, "reason": "ambiguous_fragment_position"})
                else:
                    fragments.append((index, quote, start))
    if len(exact) > 1:
        return Alignment("duplicate_exact", matched_indices=exact, coverage=1, issues=issues)
    if len(exact) == 1:
        return Alignment("exact", verdicts[exact[0]].verdict, exact, 1, issues)
    indices = [index for index, _, _ in fragments]
    if not fragments:
        reasons = {issue["reason"] for issue in issues}
        status = "wrong_source" if "wrong_source" in reasons else "wrong_dispute_type" if "wrong_dispute_type" in reasons else "no_matching_text"
        return Alignment(status, issues=issues)
    if len({quote for _, quote, _ in fragments}) != len(fragments):
        return Alignment("duplicate_fragments", matched_indices=indices, issues=issues)
    # Sentence separators and a leading review-list marker do not form a substantive subclaim.
    required = {index for index, char in enumerate(target) if not char.isspace() and char not in ".,;:!?，。；：！？"}
    bullet = re.match(r"^(?:[-*+] |\d+[.)] )", target)
    if bullet:
        required.difference_update(range(bullet.end()))
    covered = set()
    for _, quote, start in fragments:
        covered.update(range(start, start + len(quote)))
    coverage = len(required & covered) / len(required) if required else 0
    labels = {verdicts[index].verdict for index in indices}
    if len(labels) > 1:
        issues.append({"reason": "conflicting_fragment_labels"})
    if not required or not required <= covered:
        return Alignment("partial_coverage", matched_indices=indices, coverage=coverage, issues=issues)
    if len(labels) > 1:
        return Alignment("conflicting_fragment_labels", matched_indices=indices, coverage=coverage, issues=issues)
    return Alignment("complete_fragments", verdicts[indices[0]].verdict, indices, coverage, issues)
