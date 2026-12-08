import re

from contracts.schemas import ClaimVerdict, EvidenceAnchor, NeutralityBalanceReport
from engine.claim_extractor import Extraction, unique


def search_directions(extraction: Extraction, enabled: bool) -> tuple[list[str], list[str]]:
    """Search for possible omissions/dependencies, then for controls and protocol differences."""
    profile = extraction.profile
    targets = unique(t for claim in extraction.claims for t in claim.targets)
    topic = (profile.tasks or profile.methods or profile.datasets or [""])[0]
    primary = unique([*targets, topic, *profile.datasets])[:6]
    if not enabled or not extraction.claims:
        return primary, []
    contrasts = unique([*profile.baselines, *profile.methods,
                        *(" ".join([topic, p]) for p in profile.protocols[:2]),
                        f"{topic} alternative experimental protocol" if topic else ""])
    return primary, [q for q in contrasts if q not in primary][:5]


_TONE = re.compile(r"\b(?:stupid|idiotic|incompetent|dishonest)\b|愚蠢|无耻|无能|恶意灌水", re.I)


def neutralize(text: str) -> str:
    return _TONE.sub("依据待核实", text)


def balance(verdicts: list[ClaimVerdict], anchors: list[EvidenceAnchor], searched_both: bool):
    # A single verified passage may support the reviewer and oppose the paper's claim.
    valid = {a.anchor_id for a in anchors if a.char_span is not None}
    support = valid & {i for v in verdicts for i in v.supporting_anchor_ids}
    oppose = valid & {i for v in verdicts for i in v.opposing_anchor_ids}
    clean = all(not _TONE.search(v.reasoning + " " + v.recommendation) for v in verdicts)
    return NeutralityBalanceReport(
        bidirectional_search_executed=searched_both,
        supporting_evidence_count=len(support), opposing_evidence_count=len(oppose),
        neutral_tone_verified=clean,
        summary=f"按各条原始主张核对证据方向：支持 {len(support)} 处，反向 {len(oppose)} 处。"
                + ("已分别检索竞争工作与实验条件差异。" if searched_both else "本次未执行双向检索。"),
    )
