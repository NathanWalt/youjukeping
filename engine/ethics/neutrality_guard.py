import re

from contracts.schemas import ClaimVerdict, EvidenceAnchor, NeutralityBalanceReport
from engine.claim_extractor import Extraction, unique


def _qualify_with_topic(query: str, topic: str, targets: list[str]) -> str:
    q = query.strip()
    if not q or not topic or q in targets:
        return q
    if len(q.split()) <= 2 and topic.casefold() not in q.casefold():
        return f"{topic} {q}".strip()
    return q


def search_directions(extraction: Extraction, enabled: bool) -> tuple[list[str], list[str]]:
    """Search for possible omissions/dependencies, then for controls and protocol differences."""
    profile = extraction.profile
    targets = unique(t for claim in extraction.claims for t in claim.targets)
    topic = (profile.tasks or profile.methods or profile.datasets or [""])[0]
    multi_topic = " ".join(unique([*profile.tasks[:1], *profile.methods[:1], *profile.datasets[:1]])).strip()
    dataset_queries = (
        [f"{topic} {d}".strip() for d in profile.datasets[:2]]
        if topic
        else list(profile.datasets[:2])
    )
    qualified_search = [_qualify_with_topic(q, topic, targets) for q in extraction.search_queries]
    primary = unique([
        *targets,
        *qualified_search,
        multi_topic,
        topic,
        *dataset_queries,
    ])[:8]
    if not enabled or not extraction.claims:
        return primary, []
    qualified_contrast = [_qualify_with_topic(q, topic, targets) for q in extraction.contrast_queries]
    baseline_queries = [
        f"{topic} {b}".strip() if (topic and len(b.split()) <= 3 and topic.casefold() not in b.casefold()) else b
        for b in profile.baselines[:4]
    ]
    method_queries = [
        f"{topic} {m}".strip() if (topic and m != topic and topic.casefold() not in m.casefold()) else m
        for m in profile.methods[:2]
    ]
    contrasts = unique([
        *qualified_contrast,
        *baseline_queries,
        *method_queries,
        *(" ".join([topic, p]).strip() for p in profile.protocols[:2] if p),
        f"{topic} alternative experimental protocol" if topic else "",
    ])
    return primary, [q for q in contrasts if q and q not in primary][:6]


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
