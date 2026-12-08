"""Judge one dispute against located passages, with separate evidence rules for paper and literature."""

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from contracts.schemas import CandidatePaperComparison

from .claim_extractor import passages, unique
from .ethics.neutrality_guard import neutralize
from .retriever import words

Decision = Literal["supported", "partially_supported", "unsubstantiated"]
EvidenceGap = Literal["named_work", "public_date", "baseline_list", "experimental_protocol", "reported_results", "paper_excerpt"]
GAP_ADVICE = {
    "named_work": ("指定文献的身份或实质关联尚未核实。", "请提供指定文献的题名、链接和相关原文。"),
    "public_date": ("材料不足以确认指定工作在投稿时已经公开。", "请核对首个公开版本的日期。"),
    "baseline_list": ("现有摘录不足以确定实验实际包含哪些基线。", "请提供完整的基线清单及对应实验表。"),
    "experimental_protocol": ("材料未能确定关键实验条件是否可比。", "请核对任务、数据、指标和实验预算。"),
    "reported_results": ("材料未能核实所述实验结果。", "请提供相关实验表、指标和对应数值。"),
    "paper_excerpt": ("现有正文未能证实所述细节。", "请提供对应的方法、实验或讨论段落。"),
}
# These propositions make a claim about other work. A submission alone establishes neither priority
# nor the identity, availability or performance of an unexamined competitor.
EXTERNAL = re.compile(
    r"\b(?:cit(?:e|ed|ation[s]?)|prior art|priority|the first|previously (?:proposed|explored)|"
    r"well[- ]studied|missing baselines?|omits?|neglected|should (?:also )?(?:be compared|compare)|"
    r"other methods (?:are|were) designed)\b|首创|首次|引用|补引|遗漏|应.{0,6}(?:比较|对比)", re.IGNORECASE)
COMPARISON = re.compile(r"\b(?:compar(?:e[ds]?|ison)|against|baseline[s]?|outperform\w*)\b|对比|比较|优于", re.IGNORECASE)
MEASURED = re.compile(r"\b(?:measur(?:e[ds]?|ement)|tested|evaluated|achieved|scored|"
                      r"observed|accuracy|latency|experiments? (?:show|found))\b|实验表明|测得|准确率|延迟", re.IGNORECASE)


@dataclass
class ClaimSources:
    primary: list[str] = field(default_factory=list)
    literature: dict[str, CandidatePaperComparison] = field(default_factory=dict)
    targets: list[str] = field(default_factory=list)
    unresolved_targets: list[str] = field(default_factory=list)
    rule_decision: Decision | None = None

    def has_binding_rule(self, verdict):
        ids = verdict.opposing_anchor_ids if verdict.verdict == "unsubstantiated" else verdict.supporting_anchor_ids
        return self.rule_decision == verdict.verdict and bool(ids)


def passage_terms(text):
    return words(text) | set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", text))


def submission_evidence(claim, paper, title, book):
    if claim.source != "reviewer_claim":
        return []
    texts = unique(text for text, _ in passages(paper) if len(text) >= 8 and
                   not re.match(r"^(?:https?://|(?:project page|code is available)\s*:)", text, re.IGNORECASE))
    if len(texts) > 12:
        query = passage_terms(claim.quote)
        # Rare shared terms identify the relevant part of a long submission. Keep its original order.
        common = [passage_terms(text) & query for text in texts]
        frequency = {term: sum(term in terms for terms in common) for term in query}
        scores = [sum(1 / frequency[t] for t in terms) for terms in common]
        best = sorted(range(len(texts)), key=lambda i: -scores[i])[:12]
        texts = [texts[i] for i in sorted(best) if scores[i] > 0]
    return [book.input_quote("target_paper", title, text[:1100].rstrip()) for text in texts]


def reported_result(claim, ctx, anchors):
    """Offline entailment only for a complete, independently attested statement of measurement."""
    statement = claim.quote.strip().lstrip("-* ").strip()
    if ctx.targets or EXTERNAL.search(statement) or not MEASURED.search(statement):
        return None
    return next((a.anchor_id for a in anchors if a.anchor_id in ctx.primary and a.quote == statement), None)


class Finding(BaseModel):
    clause: str = Field(min_length=2, description="Exact informative phrase from the disputed statement being checked")
    basis: Literal["paper_report", "experimental_scope", "external_work"]
    stance: Literal["supporting", "opposing"]
    anchor_ids: list[str] = Field(min_length=1, description="IDs of independent passages establishing this finding")


class Assessment(BaseModel):
    claim_id: str
    verdict: Decision
    findings: list[Finding]
    evidence_gap: EvidenceGap | None = Field(default=None, description="Missing material when no part is established and there is no direct counterevidence")
    reasoning: str = Field(min_length=2, max_length=1000)
    recommendation: str = Field(min_length=2, max_length=650)
    confidence: float = Field(ge=0, le=1)


class Assessments(BaseModel):
    assessments: list[Assessment]


class CheckedFinding(Finding):
    cited_quotes: dict[str, str] = Field(description="One exact informative excerpt per anchor ID, keyed by that ID")


class CheckedAssessment(Assessment):
    findings: list[CheckedFinding]


class CheckedAssessments(BaseModel):
    assessments: list[CheckedAssessment]


INSTRUCTION = """Return exactly one three-way decision for EVERY supplied claim_id. Assess the entire
disputed statement, respecting its speaker and qualifications. Never omit a claim or return a fourth label.
For each material clause distinguish (a) what the submission actually reports, (b) what its stated
method or experiment design implies about a reviewer's concern/request, and (c) claims of omission,
priority, or comparability concerning other works. The supplied dispute type is a topic, not a
presumption that the speaker is demanding another citation. The reviewer is never evidence for itself.
Read the submission's reported findings as evidence about what the authors measured, not independent
proof of universal superiority. A request for a diagnostic experiment can be justified by a concrete
limitation or design choice already in the paper. A topic match, paper title, bibliographic mention,
or silence in a partial excerpt cannot establish a missing comparison or prove an opposing verdict.
For claims about external work use identified source passages, public dates and the supplied comparison
dimensions. A concurrent work is not automatically a mandatory baseline. Do not fill in tables,
methods, prior art or missing results from memory. Do not use a later revision to establish priority.
Use supported when the actual proposition or the scientific rationale for the requested check is
established. Use partially_supported if an identifiable material part is established and another is
contradicted or unresolved. Use unsubstantiated when evidence undercuts the claim OR none of its
material parts can be substantiated from the supplied record. In the latter case set evidence_gap,
return findings=[], use low confidence, and specify the missing material. A missing source is not
counterevidence. Never invent opposition or award partial support for a shared topic.
Give a finding for each resolved aspect, with an exact clause from the claim and only the independent
anchor IDs that establish that aspect. Assign opposite evidence its own stance. Explain in Chinese
what each passage establishes. Cite anchor IDs; keep translations and
paraphrases in plain prose. Use verbatim quotes only in the language of the source. Recommend a concrete verification.
Return JSON."""


def valid_finding(finding, verdict, sources, anchors):
    if finding.clause not in verdict.original_statement or not set(finding.anchor_ids) <= anchors.keys():
        return False
    primary = [i for i in finding.anchor_ids if i in sources.primary]
    public = [sources.literature[i] for i in finding.anchor_ids if i in sources.literature]
    if len(primary) + len(public) != len(finding.anchor_ids):
        return False
    if isinstance(finding, CheckedFinding) and (
            set(finding.cited_quotes) != set(finding.anchor_ids) or
            any(len(q.strip()) < 6 or q not in anchors[i].quote for i, q in finding.cited_quotes.items())):
        return False
    if finding.basis == "external_work":
        if not public:
            return False
        if finding.stance == "supporting":
            return all(p.is_prior_to_cutoff and p.overall_comparability != "incomparable" for p in public)
        return all(p.is_prior_to_cutoff is not None for p in public)
    if not primary or public or verdict.source != "reviewer_claim":
        return False
    if sources.unresolved_targets and any(passage_terms(finding.clause) <= passage_terms(t)
                                          for t in sources.unresolved_targets):
        return False
    # Directly reported head-to-head experiments can refute a purported omission of that named work.
    if EXTERNAL.search(finding.clause):
        return finding.stance == "opposing" and any(
            COMPARISON.search(anchors[i].quote) and any(t.casefold() in anchors[i].quote.casefold() for t in sources.targets)
            for i in primary)
    return True


def shared_phrase(text):
    # A narrow test for a literal subclaim in a checked quotation, allowing plural nouns and hyphens.
    tokens = re.findall(r"[^\W_]+", text.casefold())
    ignore = {"the", "a", "an", "using", "use", "of", "and", "with"}
    return " ".join(t.removesuffix("s") if len(t) > 4 and not t.endswith("ss") else t
                    for t in tokens if t not in ignore)


def retain_checked_part(opinion, verdict, sources, anchors):
    """Keep a literally corroborated subclaim; discard the rejected model explanation in full."""
    if opinion.verdict != "partially_supported" or sources.has_binding_rule(verdict) or verdict.source != "reviewer_claim":
        return
    retained = []
    for f in opinion.findings:
        if f.stance != "supporting" or not valid_finding(f, verdict, sources, anchors):
            continue
        phrase = shared_phrase(f.clause)
        if (f.clause == verdict.original_statement or re.match(r"\s*\[\d", f.clause)
                or EXTERNAL.search(f.clause) or len(phrase) < 8 or (phrase.isascii() and " " not in phrase)):
            continue
        # Check the full anchor too: a model-selected subquote could omit a negation or attribution.
        if any(re.search(r"\b(?:no|not|never|without|except|unlike|cannot|neither|rather than|prior work|previous methods)\b"
                         r"|未|不采用|而非|不同于", anchors[i].quote, re.IGNORECASE) for i in f.anchor_ids):
            continue
        if any(f" {phrase} " in f" {shared_phrase(q)} " for q in f.cited_quotes.values()):
            retained.append(f)
    if retained:
        verdict.verdict = "partially_supported"
        verdict.supporting_anchor_ids = unique(i for f in retained for i in f.anchor_ids)
        verdict.opposing_anchor_ids = []
        verdict.confidence = min(opinion.confidence, 0.75)
        verdict.reasoning = "可独立核对的部分为" + "、".join(
            f"「{f.clause}」（{', '.join(f.anchor_ids)}）" for f in retained) + "。其余部分仍缺少可核验依据。"
        verdict.recommendation = "请逐项核对所列摘录，并补充其余比较或优先权主张所需的原始材料。"


def apply_assessment(opinion, verdict, sources, anchors):
    if any(not valid_finding(f, verdict, sources, anchors) for f in opinion.findings):
        return "提议使用的子句、引文来源或证据方向未通过核验。"
    supporting = unique(i for f in opinion.findings if f.stance == "supporting" for i in f.anchor_ids)
    opposing = unique(i for f in opinion.findings if f.stance == "opposing" for i in f.anchor_ids)
    label = opinion.verdict
    if label == "unsubstantiated" and not opinion.findings and opinion.evidence_gap:
        if sources.has_binding_rule(verdict) or verdict.supporting_anchor_ids:
            return "已有独立证据支持至少一部分主张，须核对其适用范围。"
        gap, action = GAP_ADVICE[opinion.evidence_gap]
        works = "待核文献包括" + "、".join(sources.unresolved_targets) + "。" if sources.unresolved_targets else ""
        verdict.verdict = "unsubstantiated"
        verdict.confidence = min(0.35, opinion.confidence)
        verdict.reasoning = "当前材料不足以证实这项主张。" + gap + works
        verdict.recommendation = action
        return None
    if (label in {"supported", "partially_supported"} and not supporting) or (label == "unsubstantiated" and not opposing):
        return "提议的结论缺少对应方向的证据。"
    if sources.has_binding_rule(verdict):
        # A verified rule about an omitted, included or incompatible candidate remains binding.
        allowed = {verdict.verdict}
        if verdict.supporting_anchor_ids:
            allowed.add("partially_supported")
        if label not in allowed:
            return "提议与已核验的文献条件冲突。"
    else:
        if verdict.source != "reviewer_claim":
            return "尚无独立证据验证论文的领先主张。"
        external = [sources.literature[i] for i in supporting if i in sources.literature]
        if label == "supported" and (sources.unresolved_targets or EXTERNAL.search(verdict.original_statement) and not external):
            return "指定工作或优先权主张仍待外部文献核验。"
        if label == "supported" and any(p.overall_comparability != "comparable" for p in external):
            return "文献的公开时间或实验条件不足以建立完整可比性。"
        if label == "unsubstantiated" and sources.unresolved_targets and not all(
            any(t.casefold() in anchors[i].quote.casefold() and COMPARISON.search(anchors[i].quote) for i in opposing)
            for t in sources.unresolved_targets):
            return "无法确认反证对应所要求的工作。"
    # Verbatim source quotations and evidence IDs must exist. Chinese paraphrases of an English
    # passage are explanations; typographical quotation marks alone do not make them source quotes.
    grounded_text = [verdict.original_statement, *(anchors[i].quote for i in supporting + opposing)]
    explanation = opinion.reasoning + " " + opinion.recommendation
    allowed_ids = (set(sources.primary) | sources.literature.keys()) & anchors.keys()
    if not set(re.findall(r"(?<![A-Za-z0-9])A\d+(?![A-Za-z0-9])", explanation)) <= allowed_ids:
        return "解释中出现了该主张未提供的证据编号。"
    for quoted in re.finditer(r'["“]([^"”]{5,})["”]', explanation):
        literal = quoted[1]
        explicit = re.search(r"(?:原文(?:写道|表述|指出|为)?|逐字(?:引文|引用)?|verbatim)\s*[:：]?\s*$",
                             explanation[:quoted.start()], re.IGNORECASE)
        if (explicit or literal.isascii()) and not any(literal in text for text in grounded_text):
            return "解释中的直接引文无法在所指原文中定位。"
    verdict.verdict = label
    verdict.supporting_anchor_ids, verdict.opposing_anchor_ids = supporting, opposing
    verdict.confidence = min(opinion.confidence, 0.95)
    verdict.reasoning = neutralize(opinion.reasoning)
    verdict.recommendation = neutralize(opinion.recommendation)
    return None


def refine_verdicts(client, verdicts, anchors, contexts, cutoff):
    if not client.config.online:
        return []
    evidence = {a.anchor_id: a for a in anchors if a.char_span is not None}
    payload = []
    for v in verdicts:
        ctx = contexts[v.claim_id]
        ids = [i for i in unique([*ctx.primary, *ctx.literature]) if i in evidence]
        if not ids:
            continue
        candidates = {ctx.literature[i].paper_id: ctx.literature[i] for i in ids if i in ctx.literature}
        payload.append({"claim_id": v.claim_id, "claim": v.original_statement, "speaker": v.source, "type": v.dispute_type,
            "unresolved_named_works": ctx.unresolved_targets,
            "evidence": [evidence[i].model_dump(include={"anchor_id", "quote", "title", "source_type", "published_date"}) for i in ids],
            "conditions": [{"title": p.title, "dimensions": [d.model_dump(include={"dimension", "status", "summary"})
                                                               for d in p.dimensions]} for p in candidates.values()]})
    if not payload:
        return []
    result = client.complete(INSTRUCTION, {"submission_cutoff": cutoff, "claims": payload}, Assessments,
                             lambda: Assessments(assessments=[]))
    by_id = {v.claim_id: v for v in verdicts}
    inputs = {p["claim_id"]: p for p in payload}
    recheck = {}
    seen = set()
    counts = Counter(opinion.claim_id for opinion in result.value.assessments)
    for opinion in result.value.assessments:
        if opinion.claim_id not in inputs or opinion.claim_id in seen:
            continue
        seen.add(opinion.claim_id)
        item, ctx = by_id[opinion.claim_id], contexts[opinion.claim_id]
        if counts[item.claim_id] != 1:
            if not ctx.has_binding_rule(item):
                recheck[item.claim_id] = (None, {**inputs[item.claim_id], "verification_issue": "同一主张收到了重复判断，请给出一个结论。"})
            continue
        rejected = apply_assessment(opinion, item, ctx, evidence)
        if rejected and not ctx.has_binding_rule(item):
            item.reasoning += rejected
            recheck[item.claim_id] = (opinion.verdict, {**inputs[item.claim_id], "verification_issue": rejected})
    if result.used_model:
        for claim_id, entry in inputs.items():
            if claim_id not in seen and not contexts[claim_id].has_binding_rule(by_id[claim_id]):
                recheck[claim_id] = (None, {**entry, "verification_issue": "请给出这条遗漏主张的三选一判断。"})
    if not recheck:
        return [result]
    # One bounded verification call for a mixed or poorly cited answer. Re-assess each material
    # part independently. Nothing from the rejected opinion becomes evidence for the next call.
    checked = client.complete(INSTRUCTION + """
An earlier evidence check failed. Read the sources afresh. Decompose a compound review into the
smallest meaningful verbatim clauses and check them individually. Omit unresolved clauses from
findings and describe their limits in reasoning. Absence of evidence is not an opposing finding.
For EACH retained anchor, copy an exact excerpt into cited_quotes under that same ID. A paper_report
or experimental_scope finding requires independent target_paper passages only. An external_work
finding needs an actual external_literature passage for the correct work; include target passages
too if needed. Never infer a missing baseline, a small sample count, a prior-art claim or poor
performance from abstract silence. Use plain Chinese explanations without quoted paraphrases.
For partial support establish at least one material facet affirmatively and identify the unresolved
facet. A mere title or topical similarity is insufficient. If the independent material does not
resolve any material facet, select unsubstantiated, supply the specific evidence_gap and return empty findings.""",
        {"submission_cutoff": cutoff, "claims": [entry for _, entry in recheck.values()]},
        CheckedAssessments, lambda: CheckedAssessments(assessments=[]))
    counts = Counter(opinion.claim_id for opinion in checked.value.assessments)
    for opinion in checked.value.assessments:
        previous = recheck.pop(opinion.claim_id, None)
        if previous and counts[opinion.claim_id] == 1 and (
                previous[0] is None or opinion.verdict in {previous[0], "partially_supported", "unsubstantiated"}):
            item, ctx = by_id[opinion.claim_id], contexts[opinion.claim_id]
            if apply_assessment(opinion, item, ctx, evidence):
                retain_checked_part(opinion, item, ctx, evidence)
    return [result, checked]
