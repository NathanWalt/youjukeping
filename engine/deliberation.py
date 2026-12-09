"""Judge one dispute against located passages, with separate evidence rules for paper and literature."""

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from contracts.schemas import CandidatePaperComparison

from .claim_extractor import _is_tabular_data_line, passages, table_blocks, unique
from .ethics.evidence_locator import resolve_verbatim_span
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
PRIORITY_CLAIM = re.compile(r"\b(?:the first|first to|prior art|priority)\b|首创|首次", re.IGNORECASE)
STRICT_EXTERNAL_CLAIM = re.compile(
    r"\b(?:cit(?:e|ed|ation[s]?)|prior art|priority|the first|previously (?:proposed|explored))\b|首创|首次|引用|补引",
    re.IGNORECASE,
)
UNIVERSAL_PAPER_CLAIM = re.compile(
    r"\b(?:all (?:existing|prior|previous)|state[- ]of[- ]the[- ]art|the first)\b|全面领先|所有现有|最先进|首创|首次",
    re.IGNORECASE,
)
EMPIRICAL_CUE = re.compile(
    r"\b(?:table\s+\d+|fig(?:ure)?\.?\s+\d+|\d+\.\d+%?|ablation|baseline[s]?|protocol|however|"
    r"limitation[s]?|without|reproduc\w*|omit\w*|exclude[ds]?|split[s]?|negativ\w*|degrad\w*|worse|inferior)\b"
    r"|实验|表\s*\d+|消融|局限|基线",
    re.IGNORECASE,
)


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


_QUERY_STOPWORDS = {
    "is", "are", "was", "were", "be", "been", "do", "does", "did", "not",
    "this", "that", "these", "those", "it", "its", "as", "at", "from", "or",
    "so", "may", "can", "will", "would", "should", "have", "has", "had",
    "we", "our", "they", "their", "using", "use", "used", "such", "like",
    "also", "only", "more", "however", "earlier", "mentioned", "always",
    "section", "work", "paper",
}


def passage_terms(text):
    folded = text.casefold()
    hyphen_joined = {m[1] + m[2] for m in re.finditer(r"\b([a-z]{2,})-([a-z0-9]{2,})\b", folded)}
    base = (words(text) | hyphen_joined) - _QUERY_STOPWORDS
    return (base or words(text)) | set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", text))


def _is_self_quote(claim_quote: str, candidate_text: str) -> bool:
    if claim_quote in candidate_text or candidate_text in claim_quote:
        return True
    return (
        resolve_verbatim_span(claim_quote, candidate_text) is not None
        or resolve_verbatim_span(candidate_text, claim_quote) is not None
    )


def _independent_table_parts(claim_quote: str, table: str) -> list[str]:
    """Keep verbatim data slices when a table caption repeats the disputed claim."""
    if not _is_self_quote(claim_quote, table):
        return [table]
    pending, independent = [table], []
    while pending:
        part = pending.pop(0)
        span = resolve_verbatim_span(claim_quote, part)
        if span is not None:
            # Split instead of joining across an omission, preserving exact source offsets.
            pending[0:0] = [part[:span[0]], part[span[1]:]]
        elif (
            not _is_self_quote(claim_quote, part)
            and sum(_is_tabular_data_line(line) for line in part.splitlines()) >= 2
        ):
            independent.append(part.strip())
    return independent


_EXPLICIT_SECTION_REF_RE = re.compile(
    r"(?:(?:\bin|\bfrom|\bearlier in|\bsee|\bunder)\s+(?:the\s+)?"
    r"(related\s+works?|introduction|preliminar(?:y|ies)|method(?:s|ology)?|experiments?|results?|"
    r"ablations?|limitations?|discussion|appendix|conclusions?)(?:\s+section)?\b"
    r"|\b(related\s+works?|introduction|preliminar(?:y|ies)|method(?:s|ology)?|experiments?|results?|"
    r"ablations?|limitations?|discussion|appendix|conclusions?)\s+section\b"
    r"|(?:在|见|如)(相关工作|引言|方法|实验|结果|消融|局限性?|讨论|附录|结论)(?:部分|章节|一节)?|"
    r"(相关工作|引言|方法|实验|结果|消融|局限性?|讨论|附录|结论)(?:部分|章节|一节))",
    re.IGNORECASE,
)


def _extract_requested_sections(quote: str) -> set[str]:
    found: set[str] = set()
    for groups in _EXPLICIT_SECTION_REF_RE.findall(quote):
        raw = next((g for g in groups if g), "")
        if not raw:
            continue
        token = raw.casefold().split()[0]
        for root in ("related", "preliminar", "method", "experiment", "result", "ablation", "limitation", "conclusion"):
            if token.startswith(root):
                token = root
                break
        found.add(token)
    return found


def submission_evidence(claim, paper, title, book):
    is_paper = claim.source == "paper_claim"
    query = passage_terms(claim.quote)

    raw_items = []
    seen_texts = set()
    for text, section in passages(paper):
        if len(text) < (16 if is_paper else 8) or text in seen_texts:
            continue
        if re.match(r"^(?:https?://|(?:project page|code is available)\s*:)", text, re.IGNORECASE):
            continue
        if is_paper and _is_self_quote(claim.quote, text):
            continue
        seen_texts.add(text)
        raw_items.append((text, section or ""))

    table_parts = {
        tb: _independent_table_parts(claim.quote, tb) if is_paper else [tb]
        for tb in table_blocks(paper)
    }
    # Rank with the full caption's context, then expose only independent verbatim slices.
    tables = [tb for tb, parts in table_parts.items() if parts]
    all_term_sets = [passage_terms(text) & query for text, _ in raw_items] + [passage_terms(tb) & query for tb in tables]
    total_docs = max(1, len(all_term_sets))
    frequency = {term: sum(term in ts for ts in all_term_sets) for term in query}

    # Select up to 6 verbatim table blocks scored by log-IDF term overlap across the full paper.
    selected_tables: list[str] = []
    if tables:
        table_scores = []
        for idx, tb in enumerate(tables):
            matched = passage_terms(tb) & query
            idf_overlap = sum(math.log(1.0 + total_docs / (1.0 + frequency.get(t, total_docs))) for t in matched)
            bonus = (1.5 if re.search(r"\b(?:table|表)\s*[12]\b", tb, re.I) else 0.5) if is_paper else 0.4
            score = idf_overlap + bonus if matched else (bonus if is_paper and len(tables) <= 2 else 0.0)
            table_scores.append((-score, idx, tb))
        selected_tables = [
            tb for neg_score, _, tb in sorted(table_scores)[:6]
            if -neg_score >= 1.4
        ]

    requested_sections = _extract_requested_sections(claim.quote)

    norm_tables = [" ".join(tb.split()) for tb in selected_tables]
    filtered_raw = [(text, sec) for text, sec in raw_items if not any(" ".join(text.split()) in ntb for ntb in norm_tables)]
    prose_cap = max(7, 12 - len(selected_tables)) if is_paper else max(8, 12 - len(selected_tables))
    if len(filtered_raw) > prose_cap:
        common = [passage_terms(text) & query for text, _ in filtered_raw]
        scores = []
        for (text, sec), terms in zip(filtered_raw, common):
            idf_score = sum(math.log(1.0 + total_docs / (1.0 + frequency[t])) for t in terms if frequency.get(t))
            if idf_score > 0:
                if EMPIRICAL_CUE.search(text):
                    idf_score += 1.2 if is_paper else 0.6
                if re.search(r"experiment|result|ablation|related|limitation|discussion|appendix|实验|结果|消融|局限|附录", sec, re.I):
                    idf_score += 0.8 if is_paper else 0.5
            scores.append(idf_score)

        reserved_indices: list[int] = []
        if requested_sections:
            sec_candidates = []
            for i, (text, sec) in enumerate(filtered_raw):
                sec_f = (sec or "").casefold()
                if sec_f and any(rs in sec_f for rs in requested_sections) and len(text) >= 24:
                    sec_score = scores[i] + (1.2 if EMPIRICAL_CUE.search(text) else 0.2)
                    sec_candidates.append((-sec_score, i))
            reserved_indices = [i for _, i in sorted(sec_candidates)[:2]]

        reserved_set = set(reserved_indices)
        rem_cap = max(0, prose_cap - len(reserved_indices))
        rem_best = [
            i for i in sorted(range(len(filtered_raw)), key=lambda i: -scores[i])
            if i not in reserved_set and scores[i] > 0
        ][:rem_cap]
        chosen_indices = sorted([*reserved_indices, *rem_best])
        prose_texts = [filtered_raw[i][0] for i in chosen_indices]
    else:
        prose_texts = [text for text, _ in filtered_raw]
    combined = [part for tb in selected_tables for part in table_parts[tb]] + prose_texts
    clipped_items = [
        text.rstrip() if len(text) <= 2120 else (text[:2120].rsplit(" ", 1)[0].rstrip() or text[:2120])
        for text in combined
    ]
    return [book.input_quote("target_paper", title, text) for text in clipped_items]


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
proof of universal superiority.
When speaker is paper_claim, audit the authors' claim critically as an area chair against BOTH
independent target_paper experimental/method/limitation passages (basis: paper_report or experimental_scope,
never self-citing the claim itself) AND retrieved external_literature (basis: external_work):
- Check concrete experimental tables, split-level rankings (e.g. whether baselines beat the method on
  certain splits/metrics), baseline reproduction caveats (e.g. missing weights, uncompared Related Work
  methods, restricted protocols), and pre-cutoff external comparable works.
- Broad state-of-the-art, all-baselines, or priority paper_claim assertions cannot be marked supported
  from target_paper alone; mark partially_supported when internal experiments verify gains on tested
  baselines/splits while internal caveats, split exceptions, or omitted comparable external works bound
  the scope, or unsubstantiated when internal counter-results or omitted comparable baselines undercut it.
- Bounded methodological, transfer, or ablation paper_claim statements directly corroborated by
  independent experimental passages with no contradicting evidence may be marked supported or
  partially_supported according to their verified scope.
A request for a diagnostic experiment can be justified by a concrete limitation or design choice already
in the paper. CRITICAL POLARITY FOR REVIEWER DEMANDS: When a reviewer_claim requests adding or performing
a comparison, baseline, ablation, or citation (e.g. "Please compare your approach also to X", "omits X",
"It would be great to compare with X"), check whether target_paper ALREADY reports that comparison or
experiment in its tables, main text, or appendix. If target_paper ALREADY contains that exact comparison
(for instance, a table already evaluates distributed linear probing with FedAvg), those target_paper
passages REFUTE (stance: opposing, basis: paper_report or experimental_scope) the reviewer's missing-experiment
demand — mark the reviewer_claim unsubstantiated (NEVER supported!) and advise the authors to politely
point the reviewer to the existing table/section in their rebuttal. Conversely, when target_paper
genuinely DOES NOT contain the requested baseline or experiment and the reviewer's methodological
concern is grounded in the manuscript's experimental scope or pre-cutoff external literature, those
scope/literature passages SUPPORT (stance: supporting) the reviewer's concern — mark the reviewer_claim
partially_supported or supported (NEVER mark a reviewer_claim unsubstantiated while concluding in
reasoning that the comparison is indeed missing and the reviewer's request is reasonable!). A topic
match, paper title, bibliographic mention, or silence in a partial excerpt cannot establish a missing
comparison or prove an opposing verdict.
For claims about external work use identified source passages, public dates and the supplied comparison
dimensions. A concurrent work is not automatically a mandatory baseline. When an external candidate's
overall_comparability is partially_comparable (e.g. concurrent window or partial dataset/metric match in
its abstract) rather than comparable, a reviewer demand to compare with that external work must be judged
partially_supported rather than supported, explaining both the external work's relevance and the protocol
or scope caveats. When checking quantitative table claims, verify arithmetic deltas and check whether
oracle/Real or competing rows exceed the proposed method on specific splits/metrics. Do not fill in tables,
methods, prior art or missing results from memory. Do not use a later revision to establish priority.
Use supported when the actual proposition or the scientific rationale for the requested check is
established. Use partially_supported if an identifiable material part is established and another is
contradicted or unresolved. Use unsubstantiated when evidence undercuts the claim OR none of its
material parts can be substantiated from the supplied record. In the latter case set evidence_gap,
return findings=[], use low confidence, and specify the missing material. A missing source is not
counterevidence. Never invent opposition or award partial support for a shared topic.
Give a finding for each resolved aspect, with an exact clause from the claim and only the independent
anchor IDs that establish that aspect. CRITICAL: Each entry in claims has its own isolated evidence
array; for a given claim_id, ONLY cite anchor_ids present inside THAT claim_id's own evidence array
(never borrow an anchor_id from another claim's evidence array). Assign opposite evidence its own stance. Explain in Chinese
with concrete analytical detail what each cited passage establishes (naming specific baselines, metrics,
splits, protocol differences, and anchor IDs like A2). Keep translations and paraphrases in plain prose;
do NOT wrap Chinese paraphrases or English phrases in double quotes unless copying a verbatim substring.
Recommend a concrete, actionable verification or manuscript revision in Chinese.
Return JSON."""


def _contains_span(needle: str, haystack: str) -> bool:
    return needle in haystack or resolve_verbatim_span(needle, haystack) is not None


def valid_finding(finding, verdict, sources, anchors, sent_ids: set[str] | None = None):
    allowed_pool = anchors.keys() if sent_ids is None else (anchors.keys() & sent_ids)
    if not _contains_span(finding.clause, verdict.original_statement) or not set(finding.anchor_ids) <= allowed_pool:
        return False
    primary = [i for i in finding.anchor_ids if i in sources.primary]
    public = [sources.literature[i] for i in finding.anchor_ids if i in sources.literature]
    if len(primary) + len(public) != len(finding.anchor_ids):
        return False
    if isinstance(finding, CheckedFinding) and (
        set(finding.cited_quotes) != set(finding.anchor_ids)
        or any(len(q.strip()) < 6 or not _contains_span(q, anchors[i].quote) for i, q in finding.cited_quotes.items())
    ):
        return False
    if finding.basis == "external_work":
        if not public:
            return False
        if finding.stance == "supporting":
            return all(p.is_prior_to_cutoff and p.overall_comparability != "incomparable" for p in public)
        return all(p.is_prior_to_cutoff is not None for p in public)
    if not primary or public:
        return False
    if verdict.source == "paper_claim":
        if any(_is_self_quote(verdict.original_statement, anchors[i].quote) for i in primary):
            return False
        if PRIORITY_CLAIM.search(finding.clause) and finding.stance == "supporting":
            return False
        return True
    if verdict.source != "reviewer_claim":
        return False
    if sources.unresolved_targets and any(
        t.casefold() in finding.clause.casefold() or passage_terms(finding.clause) <= passage_terms(t)
        for t in sources.unresolved_targets
    ):
        return False
    # Priority/citation assertions or clauses naming a requested external publication cannot be supported by target_paper alone;
    # directly reported head-to-head experiments in target_paper can still oppose a purported omission.
    names_requested_target = any(t.casefold() in finding.clause.casefold() for t in sources.targets)
    if STRICT_EXTERNAL_CLAIM.search(finding.clause) or names_requested_target:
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


def retain_checked_part(opinion, verdict, sources, anchors, sent_ids: set[str] | None = None):
    """Keep a literally corroborated subclaim; discard the rejected model explanation in full."""
    if opinion.verdict not in {"supported", "partially_supported"} or sources.has_binding_rule(verdict):
        return
    retained = []
    for f in opinion.findings:
        if f.stance != "supporting" or not valid_finding(f, verdict, sources, anchors, sent_ids=sent_ids):
            continue
        phrase = shared_phrase(f.clause)
        if (f.clause == verdict.original_statement or re.match(r"\s*\[\d", f.clause)
                or (verdict.source == "reviewer_claim" and EXTERNAL.search(f.clause))
                or (verdict.source == "paper_claim" and PRIORITY_CLAIM.search(f.clause))
                or len(phrase) < 8 or (phrase.isascii() and " " not in phrase)):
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


def apply_assessment(opinion, verdict, sources, anchors, sent_ids: set[str] | None = None):
    if any(not valid_finding(f, verdict, sources, anchors, sent_ids=sent_ids) for f in opinion.findings):
        return "提议使用的子句、引文来源或证据方向未通过核验。"
    supporting = unique(i for f in opinion.findings if f.stance == "supporting" for i in f.anchor_ids)
    opposing = unique(i for f in opinion.findings if f.stance == "opposing" for i in f.anchor_ids)
    label = opinion.verdict
    if label == "unsubstantiated" and not opinion.findings and opinion.evidence_gap:
        if sources.has_binding_rule(verdict) or (sources.targets and verdict.supporting_anchor_ids):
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
        has_concurrent = any(
            p.dimensions and p.dimensions[0].status == "partially_comparable"
            for p in sources.literature.values()
        )
        if (
            verdict.supporting_anchor_ids
            or (verdict.source == "paper_claim" and supporting and opposing)
            or (has_concurrent and supporting and opposing)
        ):
            allowed.add("partially_supported")
        if label not in allowed:
            return "提议与已核验的文献条件冲突。"
        if verdict.opposing_anchor_ids and not opposing:
            return "提议遗漏了已核验的反向文献条件。"
    else:
        ext_supporting_ids = unique(
            i
            for f in opinion.findings
            if f.stance == "supporting" and f.basis == "external_work"
            for i in f.anchor_ids
            if i in sources.literature
        )
        external = [sources.literature[i] for i in ext_supporting_ids]
        if verdict.source == "paper_claim":
            if (
                label == "supported"
                and UNIVERSAL_PAPER_CLAIM.search(verdict.original_statement)
                and not any(p.is_prior_to_cutoff and p.overall_comparability == "comparable" for p in external)
            ):
                return "针对全领域最先进（SOTA）、全面领先或首创的广泛主张，仅凭论文内部汇报或部分可比外部文献最多只能确立部分支持（partially_supported），不能直接判定为全面支持。"
            if label == "supported" and opposing:
                return "已检出反向局限或例外证据，应判定为 partially_supported 或 unsubstantiated，而非全面支持。"
        else:
            if label == "supported" and (sources.unresolved_targets or EXTERNAL.search(verdict.original_statement) and not external):
                return "指定工作或优先权主张仍待外部文献核验。"
            if label == "supported" and any(p.overall_comparability != "comparable" for p in external):
                if all(p.is_prior_to_cutoff and p.overall_comparability == "partially_comparable" for p in external):
                    label = "partially_supported"
                else:
                    return "文献的公开时间或实验条件不足以建立完整可比性。"
            if label == "unsubstantiated" and sources.unresolved_targets and not all(
                any(t.casefold() in anchors[i].quote.casefold() and COMPARISON.search(anchors[i].quote) for i in opposing)
                for t in sources.unresolved_targets):
                return "无法确认反证对应所要求的工作。"
    # Verbatim source quotations and evidence IDs must exist. Chinese paraphrases of an English
    # passage are explanations; typographical quotation marks alone do not make them source quotes.
    allowed_ids = (set(sources.primary) | sources.literature.keys()) & anchors.keys()
    if sent_ids is not None:
        allowed_ids &= sent_ids
    grounded_text = [verdict.original_statement, *(anchors[i].quote for i in allowed_ids)]
    explanation = opinion.reasoning + " " + opinion.recommendation
    if not set(re.findall(r"(?<![A-Za-z0-9])A\d+(?![A-Za-z0-9])", explanation)) <= allowed_ids:
        return "解释中出现了该主张未提供的证据编号。"
    for quoted in re.finditer(r'["“]([^"”]{5,})["”]', explanation):
        literal = quoted[1]
        explicit = re.search(r"(?:原文(?:写道|表述|指出|为)?|逐字(?:引文|引用)?|verbatim)\s*[:：]?\s*$",
                             explanation[:quoted.start()], re.IGNORECASE)
        ascii_quote = literal.isascii() and len(literal.split()) >= 3
        if (explicit or ascii_quote) and not any(_contains_span(literal, text) for text in grounded_text):
            return "解释中的直接引文无法在所指原文中定位。"
    if (
        verdict.source == "reviewer_claim"
        and label == "unsubstantiated"
        and re.search(r"要求合理|意见合理|质疑合理|建议合理|确实缺失|确实遗漏", opinion.reasoning)
        and not re.search(r"不成立|缺乏依据|不合理|已经包含|已包含", opinion.reasoning)
    ):
        return "解释结论认为审稿人指出的缺失或要求合理，不应标记为 unsubstantiated（应以 supporting 证据标记为 partially_supported 或 supported）。"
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
        lit_ids = [i for i in ctx.literature if i in evidence]
        prim_ids = [
            i for i in ctx.primary
            if i in evidence
            and not (v.source == "paper_claim" and _is_self_quote(v.original_statement, evidence[i].quote))
        ]
        ids = unique([*lit_ids[:8], *prim_ids[:15]])
        if not ids:
            continue
        candidates = {ctx.literature[i].paper_id: ctx.literature[i] for i in ids if i in ctx.literature}
        compact_ev = []
        for i in ids[:23]:
            dumped = evidence[i].model_dump(include={"anchor_id", "quote", "title", "source_type", "published_date"})
            dumped["quote"] = dumped["quote"][:2400]
            compact_ev.append(dumped)
        payload.append({"claim_id": v.claim_id, "claim": v.original_statement, "speaker": v.source, "type": v.dispute_type,
            "unresolved_named_works": ctx.unresolved_targets,
            "evidence": compact_ev,
            "conditions": [{"title": p.title, "overall_comparability": p.overall_comparability,
                            "dimensions": [d.model_dump(include={"dimension", "status", "summary"})
                                           for d in p.dimensions]} for p in candidates.values()]})
    if not payload:
        return []
    result = client.complete(
        INSTRUCTION,
        {"submission_cutoff": cutoff, "claims": payload},
        Assessments,
        lambda: Assessments(assessments=[]),
        thinking="enabled",
        reasoning_effort="medium",
    )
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
        sent_first = {e["anchor_id"] for e in inputs[item.claim_id]["evidence"]}
        rejected = apply_assessment(opinion, item, ctx, evidence, sent_ids=sent_first)
        if rejected and not ctx.has_binding_rule(item):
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
        CheckedAssessments,
        lambda: CheckedAssessments(assessments=[]),
        thinking="enabled",
        reasoning_effort="low",
    )
    counts = Counter(opinion.claim_id for opinion in checked.value.assessments)
    for opinion in checked.value.assessments:
        previous = recheck.pop(opinion.claim_id, None)
        if previous and counts[opinion.claim_id] == 1:
            _, prev_entry = previous
            sent_retry = {e["anchor_id"] for e in prev_entry["evidence"]}
            item, ctx = by_id[opinion.claim_id], contexts[opinion.claim_id]
            if apply_assessment(opinion, item, ctx, evidence, sent_ids=sent_retry):
                retain_checked_part(opinion, item, ctx, evidence, sent_ids=sent_retry)
    return [result, checked]
