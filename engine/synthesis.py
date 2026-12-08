"""Build per-claim evidence bundles and constrain model judgments to those bundles."""

from dataclasses import dataclass, field
import re

from pydantic import BaseModel, Field

from contracts.schemas import CandidatePaperComparison, ClaimVerdict, EvidenceAnchor, VerdictLabel
from .claim_extractor import DisputedClaim, StudyProfile, unique
from .ethics.evidence_locator import SourceText, source_key
from .ethics.neutrality_guard import neutralize
from .llm_client import StructuredClient
from .retriever import Literature, names_work, words


@dataclass
class EvidenceBook:
    sources: dict = field(default_factory=dict)
    anchors: list[EvidenceAnchor] = field(default_factory=list)

    def add(self, anchor: EvidenceAnchor):
        for existing in self.anchors:
            if (source_key(anchor), anchor.quote, anchor.stance) == (
                    source_key(existing), existing.quote, existing.stance):
                return existing.anchor_id
        self.anchors.append(anchor)
        return anchor.anchor_id

    def input_quote(self, source_type, title, quote, stance="neutral"):
        return self.add(EvidenceAnchor(
            anchor_id=f"A{len(self.anchors) + 1}", source_type=source_type, title=title,
            venue_or_source="投稿材料" if source_type == "target_paper" else "审稿材料",
            quote=quote, stance=stance,
        ))

    def literature_quotes(self, paper, stance):
        ids = []
        for p in paper.passages[:4]:
            if not p.text.strip():
                continue
            anchor = EvidenceAnchor(
                anchor_id=f"A{len(self.anchors) + 1}", source_type="external_literature", title=paper.title,
                venue_or_source=paper.source, published_date=paper.published_date, url=p.url or paper.url,
                section=p.section, quote=p.text[:640].strip(), stance=stance,
            )
            # The coordinate system for a section URL is its collected source passages in order.
            key = source_key(anchor)
            if key not in self.sources:
                source = "\n\n".join(x.text for x in paper.passages if (x.url or paper.url) == anchor.url)
                self.sources[key] = SourceText(source, source, p.section)
            ids.append(self.add(anchor))
        return ids

    def paired_anchors(self, match, title, paper):
        p = next(x for x in paper.passages if match.candidate_quote in x.text)
        target_id = self.input_quote("target_paper", title, match.target_quote)
        candidate_id = self.add(EvidenceAnchor(anchor_id=f"A{len(self.anchors) + 1}",
            source_type="external_literature", title=paper.title, venue_or_source=paper.source,
            url=p.url or paper.url, published_date=paper.published_date, section=p.section, quote=match.candidate_quote))
        return [target_id, candidate_id]


def stance_for(claim, comparison, included, known_baselines):
    dims = {d.dimension: d.status for d in comparison.dimensions}
    if claim.dispute_type == "citation_dispute":
        if dims["publication_window"] == "incomparable" or dims["substantive_relevance"] == "incomparable":
            return "opposing"
        if comparison.overall_comparability == "comparable":
            return "supporting"
        return "neutral"
    demand = claim.source == "reviewer_claim"
    if included:
        return "opposing" if demand else "neutral"
    if comparison.overall_comparability == "comparable" and known_baselines:
        return "supporting" if demand else "opposing"
    if comparison.overall_comparability == "incomparable" or dims["publication_window"] == "partially_comparable":
        return "opposing" if demand else "supporting"
    return "neutral"


def summarize(claim, supporting, opposing, missing_targets):
    if (not supporting and not opposing) or missing_targets:
        return ("abstained_insufficient_evidence", 0.35,
                "现有文本或候选文献不足以核对该主张的适用范围。", "请补充指定文献、已比较基线及原始实验设置。")
    if claim.dispute_type == "citation_dispute":
        if opposing and not supporting:
            return ("unsubstantiated", 0.88, "该文献的时间窗口或实质关联未满足此项引用要求。",
                    "回复可写「感谢推荐。我们核对了两项工作的问题定义、方法和协议。请指出具体借用或直接依赖之处，以便补充恰当引用。」")
        if supporting and not opposing:
            return ("supported", 0.86, "指定文献与研究问题及数据或核心方法有实质交集。", "补充引用，说明借鉴内容和方法差异。")
        return "partially_supported", 0.72, "所要求引用的文献具有不同程度的实质关联。", "分别说明每篇文献与本工作的关系。"
    if claim.source == "paper_claim":
        if opposing:
            return ("unsubstantiated", 0.88, "已列出的比较未覆盖较早公开且实验条件可比的工作，全面领先的表述证据不足。",
                    "补充同预算、同指标的直接比较，或将领先结论收窄到已测基线。")
        return ("abstained_insufficient_evidence", 0.45, "现有材料可以界定比较范围，仍缺少直接成绩来确认全面领先。",
                "请补充对应实验表格和数值，核实领先的具体范围。")
    if supporting and opposing:
        return "partially_supported", 0.73, "部分候选可直接比较，另一些存在时间或协议差异。", "分别处理可比基线与同期或异构工作。"
    if supporting:
        return "supported", 0.88, "已列基线未覆盖在截稿前公开、且任务与实验条件对应的候选工作。", "补做直接比较，并核实原文完整基线表。"
    return ("unsubstantiated", 0.84, "已有比较、公开时间或实验协议限制了这项强制补比要求。",
            "在回复中列出已做比较、公开日期与关键协议差异。")


def dimension_anchors(dimension, available, profile, evidence):
    fields = {"task_alignment": ("tasks",), "dataset_and_metric": ("datasets", "metrics"),
              "compute_and_protocol": ("protocols",),
              "substantive_relevance": ("tasks", "methods", "theories", "datasets")}
    terms = [words(v) for field in fields[dimension] for v in getattr(profile, field)]
    return [i for i in available if any(t and t <= words(evidence[i].quote) for t in terms)]


def assess_claim(index: int, claim: DisputedClaim, profile: StudyProfile, title: str,
                 papers: dict[str, Literature], ranked: list[CandidatePaperComparison], book: EvidenceBook,
                 condition_anchor_ids: list[str], matches: dict) -> ClaimVerdict:
    source = "target_paper" if claim.source == "paper_claim" else "review_comment"
    book.input_quote(source, title if source == "target_paper" else "审稿意见", claim.quote)
    demands = claim.targets if claim.source == "reviewer_claim" else []
    missing = any(not any(names_work(t, papers[c.paper_id]) for c in ranked) for t in demands)
    if (claim.dispute_type == "citation_dispute" and not demands) or not (
        profile.tasks or profile.datasets or profile.methods or profile.protocols
    ):
        missing = True
    supporting, opposing, compared = [], [], []
    examples = {}
    for candidate in ranked:
        paper = papers[candidate.paper_id]
        if demands and not any(names_work(t, paper) for t in demands):
            continue
        candidate = candidate.model_copy(deep=True)
        included = any(names_work(b, paper) for b in profile.baselines)
        stance = stance_for(claim, candidate, included, bool(profile.baselines))
        ids = book.literature_quotes(paper, stance)
        if stance == "supporting":
            supporting.extend(ids)
        elif stance == "opposing":
            opposing.extend(ids)
        if ids and stance != "neutral" and stance not in examples:
            if claim.dispute_type == "citation_dispute":
                condition = candidate.dimensions[-1]
            else:
                condition = next((d for d in candidate.dimensions if d.status == "incomparable"), candidate.dimensions[0])
            name = (paper.aliases or [paper.title])[0]
            examples[stance] = f"{name}（{paper.published_date or '日期待核'}）：{condition.summary}"
        evidence = {a.anchor_id: a for a in book.anchors}
        paired = {m.dimension: m for m in matches.get(paper.paper_id, ())}
        for dim in candidate.dimensions:
            if dim.dimension == "publication_window":
                dim.evidence_anchor_ids = ids[:1] if candidate.published_date else []
            else:
                dim.evidence_anchor_ids = (dimension_anchors(dim.dimension, ids, paper.profile, evidence)
                    + dimension_anchors(dim.dimension, condition_anchor_ids, profile, evidence))
                match = paired.get(dim.dimension)
                if match and match.status == dim.status:
                    dim.evidence_anchor_ids = book.paired_anchors(match, title, paper)
        compared.append(candidate)
    if claim.source == "reviewer_claim" and not demands and not supporting:
        missing = True
    verdict, confidence, reasoning, recommendation = summarize(claim, supporting, opposing, missing)
    if verdict != "abstained_insufficient_evidence":
        reasoning += " ".join(examples.values())
    return ClaimVerdict(
        claim_id=f"C{index}", source=claim.source, original_statement=claim.quote,
        dispute_type=claim.dispute_type, verdict=verdict, confidence=confidence, reasoning=reasoning,
        recommendation=recommendation, supporting_anchor_ids=supporting, opposing_anchor_ids=opposing,
        compared_papers=compared,
    )


class ModelAssessment(BaseModel):
    claim_id: str
    verdict: VerdictLabel
    evidence_ids: list[str] = Field(min_length=1)
    reasoning: str = Field(min_length=2, max_length=850)
    recommendation: str = Field(min_length=2, max_length=650)
    confidence: float = Field(ge=0, le=1)


class Assessments(BaseModel):
    assessments: list[ModelAssessment]


def refine_verdicts(client: StructuredClient, verdicts, anchors):
    if not verdicts or not client.config.online:
        return None
    evidence = {a.anchor_id: a for a in anchors}
    payload = []
    for v in verdicts:
        allowed = unique([*v.supporting_anchor_ids, *v.opposing_anchor_ids])
        if not allowed:
            continue
        payload.append({
            "claim_id": v.claim_id, "claim": v.original_statement, "claim_source": v.source, "type": v.dispute_type,
            "maximum_conclusion": v.verdict, "evidence": [
                evidence[i].model_dump(include={"anchor_id", "quote", "stance", "published_date"})
                for i in allowed if i in evidence],
            "conditions": [{"title": p.title, "dimensions": [d.model_dump() for d in p.dimensions]}
                           for p in v.compared_papers],
        })
    if not payload:
        return None
    result = client.complete(
        "Evaluate each dispute against its cited evidence and temporal/experimental conditions. "
        "Use Chinese for reasoning and a constructive recommendation. Cite only supplied IDs. "
        "Decide if the maximum conclusion is warranted or weaken it. Do not infer identities, invent "
        'results, or treat citations as proof of merit. Example with insufficient evidence: {"assessments":[]}.',
        {"claims": payload}, Assessments, lambda: Assessments(assessments=[]),
    )
    by_id = {v.claim_id: v for v in verdicts}
    for opinion in result.value.assessments:
        item = by_id.get(opinion.claim_id)
        if item is None or not set(opinion.evidence_ids) <= set(item.supporting_anchor_ids + item.opposing_anchor_ids):
            continue
        allowed = {item.verdict, "abstained_insufficient_evidence"}
        if item.verdict != "abstained_insufficient_evidence" and item.supporting_anchor_ids:
            allowed.add("partially_supported")
        if opinion.verdict not in allowed:
            continue
        cited_text = " ".join(evidence[i].quote for i in opinion.evidence_ids)
        explanation = opinion.reasoning + opinion.recommendation
        if any(q not in cited_text and q not in item.original_statement
               for q in re.findall(r'["“]([^"”]{5,})["”]', explanation)):
            continue
        item.verdict = opinion.verdict
        item.confidence = min(opinion.confidence, item.confidence)
        item.reasoning = neutralize(opinion.reasoning)
        item.recommendation = neutralize(opinion.recommendation)
    return result
