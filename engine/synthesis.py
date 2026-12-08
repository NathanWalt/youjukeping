"""Build per-claim evidence bundles and constrain model judgments to those bundles."""

import re
from dataclasses import dataclass, field

from contracts.schemas import CandidatePaperComparison, ClaimVerdict, EvidenceAnchor

from .claim_extractor import DisputedClaim, StudyProfile
from .deliberation import EXTERNAL, ClaimSources, reported_result, submission_evidence
from .ethics.evidence_locator import SourceText, source_key
from .retriever import Literature, names_work, title_key, words


def _clip_quote(text: str, limit: int = 640) -> str:
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[:limit].rsplit(" ", 1)[0].strip()
    return cut or cleaned[:limit].strip()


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
                section=p.section, quote=_clip_quote(p.text, 640), stance=stance,
            )
            # The coordinate system for a section URL is its collected source passages in order.
            key = source_key(anchor)
            if key not in self.sources:
                source = "\n\n".join(x.text for x in paper.passages if (x.url or paper.url) == anchor.url)
                self.sources[key] = SourceText(source, source)
            ids.append(self.add(anchor))
        return ids

    def paired_anchors(self, match, title, paper):
        p = next(x for x in paper.passages if match.candidate_quote in x.text)
        target_id = self.input_quote("target_paper", title, match.target_quote)
        candidate_id = self.add(EvidenceAnchor(anchor_id=f"A{len(self.anchors) + 1}",
            source_type="external_literature", title=paper.title, venue_or_source=paper.source,
            url=p.url or paper.url, published_date=paper.published_date, section=p.section, quote=match.candidate_quote))
        return [target_id, candidate_id]


WORK_DEMAND = re.compile(
    r"\b(?:omit\w*|missing|overlook\w*|lack\w*|neglect\w*|should|must|please|"
    r"need(?:ed)?|necessary|cite|citation|fail\w* to compare|"
    r"compar(?:e|ing|ison)\s+(?:with|to|against)|be\s+discussed|"
    r"limits?\s+the\s+originality|previously\s+explored|"
    r"would be (?:better|great|helpful)|recommend\w*|suggest\w*)\b|"
    r"遗漏|缺少|应|补引|须|未比较|建议.{0,8}(?:比较|对比|引用)",
    re.IGNORECASE,
)


def _is_concurrent_discussion_only(quote: str) -> bool:
    return bool(
        re.search(
            r"not\s+qualify\s+as\s+[\"“']?prior\s+art|not\s+suggesting.{0,35}novelty|\bconcurrent\b|同期工作",
            quote,
            re.I,
        )
    ) and not bool(re.search(r"\b(?:must|reject\w*)\b|必须引用|否则拒稿", quote, re.I))
UNIVERSAL_SUPERIORITY = re.compile(
    r"\b(?:all (?:existing|prior|previous|compared)|state[- ]of[- ]the[- ]art|surpass(?:es)? (?:all|existing)|"
    r"best (?:overall )?(?:results|performance))\b|全面领先|所有(?:现有|已有)|最先进|最佳性能",
    re.IGNORECASE,
)


def stance_for(claim, comparison, included, known_baselines):
    dims = {d.dimension: d.status for d in comparison.dimensions}
    if claim.source == "reviewer_claim" and not WORK_DEMAND.search(claim.quote):
        return "neutral"
    if claim.dispute_type == "citation_dispute":
        if dims["publication_window"] == "incomparable" or dims["substantive_relevance"] == "incomparable":
            return "opposing"
        if dims["publication_window"] == "partially_comparable":
            if dims["substantive_relevance"] == "comparable" and _is_concurrent_discussion_only(claim.quote):
                return "supporting"
            return "opposing"
        if comparison.overall_comparability == "comparable":
            return "supporting"
        return "neutral"
    demand = claim.source == "reviewer_claim"
    if included:
        return "opposing" if demand else "neutral"
    if comparison.overall_comparability == "comparable" and known_baselines:
        if demand:
            return "supporting"
        if UNIVERSAL_SUPERIORITY.search(claim.quote):
            return "opposing"
    if (
        demand
        and known_baselines
        and comparison.overall_comparability == "partially_comparable"
        and dims["publication_window"] == "comparable"
        and dims["task_alignment"] in {"comparable", "partially_comparable"}
    ):
        return "supporting"
    if demand and claim.targets and (comparison.overall_comparability == "incomparable"
                                    or dims["publication_window"] == "partially_comparable"):
        return "opposing"
    return "neutral"


def summarize(claim, supporting, opposing, missing_targets, compared=()):
    if (not supporting and not opposing) or missing_targets:
        return (None, 0.35,
                "现有文本或候选文献不足以核对该主张的适用范围。", "请补充指定文献、已比较基线及原始实验设置。")
    if claim.dispute_type == "citation_dispute":
        if opposing and not supporting:
            return ("unsubstantiated", 0.88, "该文献的时间窗口或实质关联未满足此项引用要求。",
                    "回复可写「感谢推荐。我们核对了两项工作的问题定义、方法和协议。请指出具体借用或直接依赖之处，以便补充恰当引用。」")
        if supporting and not opposing:
            if any(c.dimensions and c.dimensions[0].status == "partially_comparable" for c in compared):
                return (
                    "partially_supported",
                    0.78,
                    "该文献公开于截稿前四个月同期窗口内，不构成否定新颖性的先验文献义务；但问题设定与数据集重合，作为同期独立工作补充讨论具有合理性。",
                    "建议在回复中援引会议同期工作保护政策说明独立研发时间线，并在终稿相关工作章节简要补充讨论该同期预印本。",
                )
            return ("supported", 0.86, "指定文献与研究问题及数据或核心方法有实质交集。", "补充引用，说明借鉴内容和方法差异。")
        return "partially_supported", 0.72, "所要求引用的文献具有不同程度的实质关联。", "分别说明每篇文献与本工作的关系。"
    if claim.source == "paper_claim":
        if opposing:
            return ("unsubstantiated", 0.88, "已列出的比较未覆盖较早公开且实验条件可比的工作，全面领先的表述证据不足。",
                    "补充同预算、同指标的直接比较，或将领先结论收窄到已测基线。")
        return (None, 0.35, "现有材料可以界定比较范围，仍缺少直接成绩来确认全面领先。",
                "请补充对应实验表格和数值，核实领先的具体范围。")
    if supporting and opposing:
        return "partially_supported", 0.73, "部分候选可直接比较，另一些存在时间或协议差异。", "分别处理可比基线与同期或异构工作。"
    if supporting:
        if compared and not any(c.overall_comparability == "comparable" for c in compared):
            return (
                "partially_supported",
                0.76,
                "已列基线未覆盖在截稿前公开的近期相关竞争工作，但双方评测基准或具体实验协议存在部分差异。",
                "建议补充与该近期方法的同设置对比实验，或在回复与正文中说明评测数据集及设定差异。",
            )
        return "supported", 0.88, "已列基线未覆盖在截稿前公开、且任务与实验条件对应的候选工作。", "补做直接比较，并核实原文完整基线表。"
    return ("unsubstantiated", 0.84, "已有比较、公开时间或实验协议限制了这项强制补比要求。",
            "在回复中列出已做比较、公开日期与关键协议差异。")


def dimension_anchors(dimension, available, profile, evidence):
    fields = {"task_alignment": ("tasks",), "dataset_and_metric": ("datasets", "metrics"),
              "compute_and_protocol": ("protocols",),
              "substantive_relevance": ("tasks", "methods", "theories", "datasets")}
    terms = [words(v) for field in fields[dimension] for v in getattr(profile, field)]
    return [i for i in available if any(t and t <= words(evidence[i].quote) for t in terms)]


def resolve_requested_works(targets, ranked, papers, profile: StudyProfile | None = None):
    resolved, missing = set(), []
    domain_terms = words(" ".join([*(profile.tasks if profile else ()), *(profile.methods if profile else ())]))
    for target in targets:
        matches = [c for c in ranked if names_work(target, papers[c.paper_id])]
        exact = [c for c in matches if title_key(target) in {
            title_key(s) for s in (papers[c.paper_id].title, c.paper_id, *papers[c.paper_id].aliases)}]
        if not exact and len(words(target)) < 3:
            # A shared acronym before a colon can name multiple unrelated papers.
            filtered = []
            for c in matches:
                task_status = c.dimensions[1].status
                if task_status in {"comparable", "partially_comparable"}:
                    filtered.append(c)
                elif task_status != "incomparable" and domain_terms:
                    cand_blob = papers[c.paper_id].title + " " + " ".join(x.text for x in papers[c.paper_id].passages)
                    if domain_terms & words(cand_blob):
                        filtered.append(c)
            matches = filtered
        selected = exact or matches
        if len(selected) == 1 and papers[selected[0].paper_id].passages:
            resolved.add(selected[0].paper_id)
        else:
            missing.append(target)
    return resolved, missing


def assess_claim(index: int, claim: DisputedClaim, profile: StudyProfile, title: str,
                 papers: dict[str, Literature], ranked: list[CandidatePaperComparison], book: EvidenceBook,
                 condition_anchor_ids: list[str], matches: dict) -> tuple[ClaimVerdict, ClaimSources]:
    source = "target_paper" if claim.source == "paper_claim" else "review_comment"
    book.input_quote(source, title if source == "target_paper" else "审稿意见", claim.quote)
    demands = claim.targets if claim.source == "reviewer_claim" and (
        WORK_DEMAND.search(claim.quote) or EXTERNAL.search(claim.quote)) else []
    # Generic families remain search terms. They do not identify a particular paper to resolve.
    demands = [t for t in demands if not (t[:1].islower() and
               re.search(r"\b(?:models|methods|baselines|approaches|architectures|systems)$", t)
               and not re.search(rf'["“《]{re.escape(t)}["”》]|\[\d+\*?\]\s*{re.escape(t)}', claim.quote))]
    ctx = ClaimSources(targets=demands, primary=submission_evidence(claim, book.sources["target_paper", title].safe, title, book))
    identified, ctx.unresolved_targets = resolve_requested_works(demands, ranked, papers, profile)
    missing = bool(ctx.unresolved_targets)
    if (claim.dispute_type == "citation_dispute" and not demands) or not (
        profile.tasks or profile.datasets or profile.methods or profile.protocols
    ):
        missing = True
    supporting, opposing, compared = [], [], []
    unjudged = set()
    examples = {}
    paper_body_folded = book.sources["target_paper", title].safe.casefold()
    for candidate in ranked:
        paper = papers[candidate.paper_id]
        if demands and candidate.paper_id not in identified:
            continue
        candidate = candidate.model_copy(deep=True)
        short_title = paper.title.split(":")[0].strip()
        in_body = (
            len(short_title) >= 4
            and len(words(short_title)) <= 4
            and re.search(r"[A-Z0-9-]{2,}", short_title) is not None
            and short_title.casefold() in paper_body_folded
        )
        included = any(names_work(b, paper) for b in profile.baselines) or (
            claim.source == "paper_claim" and in_body
        )
        stance = stance_for(claim, candidate, included, bool(profile.baselines))
        if stance == "neutral":
            unjudged.add(candidate.paper_id)
        ids = book.literature_quotes(paper, stance)
        if stance != "neutral" or demands or (
            candidate.is_prior_to_cutoff is not False
            and candidate.dimensions[1].status != "incomparable"
            and len(ctx.literature) < 16
        ):
            keep_ids = ids if (stance != "neutral" or demands) else ids[:2]
            for anchor_id in keep_ids:
                ctx.literature[anchor_id] = candidate
        if stance == "supporting":
            supporting.extend(ids)
        elif stance == "opposing":
            opposing.extend(ids)
        if ids and stance != "neutral" and stance not in examples:
            if claim.dispute_type == "citation_dispute":
                condition = (
                    candidate.dimensions[0]
                    if candidate.dimensions[0].status in ("incomparable", "partially_comparable")
                    else candidate.dimensions[-1]
                )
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
                    if ids and ids[0] in ctx.literature:
                        ctx.literature[dim.evidence_anchor_ids[1]] = candidate
        compared.append(candidate)
    if claim.source == "reviewer_claim" and not demands and not supporting:
        missing = True
    if len(demands) > 1 and unjudged & identified:
        missing = True
    verdict, confidence, reasoning, recommendation = summarize(claim, supporting, opposing, missing, compared)
    direct = reported_result(claim, ctx, book.anchors) if verdict is None and not opposing else None
    if direct:
        supporting = [direct]
        verdict, confidence = "supported", 0.88
        reasoning = "论文原文逐字报告了这项测量结果，可核实审稿意见对该结果的转述。"
        recommendation = "核对相应实验表中的评测设置和数值。"
    ctx.rule_decision = verdict if (demands or claim.source == "paper_claim") else None
    if verdict is not None:
        reasoning += " ".join(examples.values())
    elif ctx.unresolved_targets:
        reasoning = "缺少以下指定工作的可核验原文：" + "、".join(ctx.unresolved_targets) + "。"
    elif missing and len(demands) > 1 and unjudged:
        reasoning = "部分指定工作的比较条件仍待核实，现有材料不足以支持整项要求。"
    elif not compared and not ctx.primary:
        reasoning = "没有取得可核验的候选文献或与该意见对应的论文段落。"
    elif not supporting and not opposing:
        reasoning = "现有摘录未建立该意见所需的实验结果、比较条件或文献关系。"
    if verdict is None:
        if supporting and claim.source == "reviewer_claim":
            verdict, confidence = "partially_supported", 0.60
            reasoning = "已核实的文献支持这项要求的一部分。" + examples.get("supporting", "") + reasoning
        else:
            verdict = "unsubstantiated"
            reasoning = "根据本次提供的证据，这项主张缺少依据。" + reasoning
    return ClaimVerdict(
        claim_id=f"C{index}", source=claim.source, original_statement=claim.quote,
        dispute_type=claim.dispute_type, verdict=verdict, confidence=confidence, reasoning=reasoning,
        recommendation=recommendation, supporting_anchor_ids=supporting, opposing_anchor_ids=opposing,
        compared_papers=compared,
    ), ctx
