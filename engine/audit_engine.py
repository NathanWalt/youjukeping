"""Synchronous, request-scoped orchestration of the six public audit stages."""

from contextlib import contextmanager
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
from time import monotonic
from typing import Optional
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field

from contracts.engine_protocol import EvidenceEngineProtocol, ProgressCallback
from contracts.schemas import AuditRequest, AuditResult, FairnessRerankReport, SSEProgressEvent
from .claim_extractor import Extraction, StudyProfile, extract_claims, passages, profile_from_text, unique
from .comparability import SemanticMatch, compare_paper
from .config import EngineConfig, ROOT
from .deliberation import refine_verdicts
from .ethics.accountability import accountability
from .ethics.evidence_locator import SourceText, ground_verdicts
from .ethics.fairness_reranker import rerank
from .ethics.neutrality_guard import balance, search_directions
from .ethics.privacy_sanitizer import sanitize_privacy
from .ethics.prompt_injection_shield import shield_documents
from .llm_client import StructuredClient
from .retriever import AcademicRetriever, deduplicate, names_work, relevance
from .synthesis import EvidenceBook, assess_claim


STAGES = [
    ("parse_document", "解析材料"), ("extract_claims", "提取主张"), ("retrieve_literature", "检索公开文献"),
    ("compare_conditions", "核对实验条件"), ("ethics_guardrails", "核验证据与伦理护栏"),
    ("synthesize_verdict", "生成评议"),
]


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def stage(index: int, callback, skipped=False):
    name, title = STAGES[index - 1]
    def emit(status, detail):
        if callback:
            callback(SSEProgressEvent(step_index=index, stage=name, title=title, detail=detail,
                                      status=status, timestamp=now()))
    emit("running", "输入已拦截，跳过此阶段的处理。" if skipped else title)
    try:
        yield
    except Exception:
        emit("error", f"{title}未完成。")
        raise
    emit("completed", "已跳过。" if skipped else f"{title}完成。")


def materials(request: AuditRequest, cases_dir: Path):
    case = {}
    if request.case_id:
        if not re.fullmatch(r"case_[A-Za-z0-9_-]+", request.case_id):
            raise ValueError("无效的演示案例 ID")
        path = cases_dir / f"{request.case_id}.json"
        if not path.is_file():
            raise ValueError(f"找不到演示案例 {request.case_id}")
        data = json.loads(path.read_bytes())
        # Only these four fields cross the case-file / inference boundary.
        case = {k: data[k] for k in ("title", "paper_excerpt", "review_excerpt", "submission_cutoff_date")}
    paper = request.paper_text if request.paper_text is not None else case.get("paper_excerpt", "")
    review = request.review_text if request.review_text is not None else case.get("review_excerpt", "")
    title = request.paper_title or case.get("title") or "待核查论文"
    cutoff = request.submission_cutoff_date
    if "submission_cutoff_date" not in request.model_fields_set:
        cutoff = case.get("submission_cutoff_date", cutoff)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cutoff):
        raise ValueError("投稿截止日期应为 YYYY-MM-DD")
    date.fromisoformat(cutoff)
    return paper, review, title, cutoff


class CandidateProfile(BaseModel):
    paper_id: str
    profile: StudyProfile = Field(default_factory=StudyProfile)
    comparisons: list[SemanticMatch] = Field(default_factory=list)


class Profiles(BaseModel):
    papers: list[CandidateProfile]


def enrich_public_profiles(client, paper_text, papers, named_works=()):
    """Compare unfamiliar papers by meaning. Each matched condition needs a quote from both sides."""
    unfamiliar = [p for p in papers if p.source != "arXiv v1" and p.passages]
    # Keep requested works first and bound the paired-quote response to a single model call.
    unfamiliar.sort(key=lambda p: not any(names_work(term, p) for term in named_works))
    unknown = {p.paper_id: p for p in unfamiliar[:8]}
    if not unknown or not client.config.online:
        return None, {}
    sources = {k: p.title + "\n" + "\n".join(x.text for x in p.passages)[:1800] for k, p in unknown.items()}
    result = client.complete(
        'Extract task, datasets, metrics, method and experimental protocol as exact text fragments of '
        'each public paper. Compare it to the submission by meaning, including paraphrases across languages. '
        'For each comparison give one exact, informative quote on each side. A dataset-and-metric match '
        'requires both. Compute/protocol requires compatible budgets and procedures. Substantive relevance '
        'requires a concrete overlap in problem, data, method or theory. Omit unsupported dimensions. '
        'Example without evidence: {"papers":[]}.',
        {"submission": paper_text[:18000], "public_sources": sources}, Profiles, lambda: Profiles(papers=[]),
    )
    matches = {}
    for item in result.value.papers:
        if item.paper_id not in unknown:
            continue
        profile = unknown[item.paper_id].profile
        for field in StudyProfile.model_fields:
            grounded = [v for v in getattr(item.profile, field) if 1 < len(v) <= 100
                        and v.casefold() in sources[item.paper_id].casefold()]
            setattr(profile, field, unique([*getattr(profile, field), *grounded]))
        verified = {m.dimension: m for m in item.comparisons if m.target_quote in paper_text
                    and any(m.candidate_quote in p.text for p in unknown[item.paper_id].passages[:4])}
        matches[item.paper_id] = tuple(verified.values())
    return result, matches


def safe_literature(papers, ethics, privacy, alert, cutoff):
    clean = []
    for paper in papers:
        if paper.published_date and paper.published_date <= cutoff:
            historical = [p for p in paper.passages if not p.available_on or p.available_on <= cutoff]
            if len(historical) < len(paper.passages):
                # An early v1 date does not backdate claims introduced in a later abstract.
                paper = paper.model_copy(update={"passages": historical, "profile": profile_from_text(
                    paper.title + "\n" + "\n".join(p.text for p in historical))})
        original = [paper.title, *(p.text for p in paper.passages)]
        redacted, pr = sanitize_privacy(original, ethics.enable_privacy_sanitization)
        sanitized, shield = shield_documents(redacted, ethics.enable_prompt_injection_shield)
        if shield.detected:
            alert.detected, alert.risk_level, alert.action_taken = True, "high", "sanitized_and_isolated"
            alert.matched_patterns = unique([*alert.matched_patterns, *shield.matched_patterns])
            alert.sanitized_snippets = unique([*alert.sanitized_snippets, *shield.sanitized_snippets])
        if pr.redacted_items_count:
            privacy.redacted_items_count += pr.redacted_items_count
            privacy.notes.extend(pr.notes)
        if pr.deanonymization_blocked or not sanitized[0].strip():
            continue
        if sanitized != original:
            # A masked excerpt has no trustworthy public-source offset. Drop it from evidence.
            valid = [p for p, before, after in zip(paper.passages, original[1:], sanitized[1:]) if before == after]
            paper = paper.model_copy(update={"title": sanitized[0].strip(), "passages": valid,
                "profile": profile_from_text(sanitized[0] + "\n" + "\n".join(p.text for p in valid))})
        clean.append(paper)
    return clean


def comparison_lists(extraction, papers, cutoff, fairness_enabled, matches):
    ranked, reports = {}, []
    for kind in dict.fromkeys(c.dispute_type for c in extraction.claims):
        targets = [t for c in extraction.claims if c.dispute_type == kind for t in c.targets]
        citation = kind == "citation_dispute"
        topics = [*extraction.profile.tasks, *extraction.profile.datasets, *extraction.profile.baselines]
        candidates = []
        for p in papers:
            named = any(names_work(t, p) for t in targets)
            if citation and not named:
                continue
            paired = matches.get(p.paper_id, ())
            if not citation and not named and not paired and topics and not any(relevance(t, p) >= 0.4 for t in topics):
                continue
            candidates.append(compare_paper(extraction.profile, p, cutoff, citation, paired))
        ranked[kind], report = rerank(candidates, fairness_enabled, cutoff)
        reports.append(report)
    if len(reports) == 1:
        return ranked, reports[0]
    return ranked, FairnessRerankReport(applied=fairness_enabled and bool(reports),
        rank_changes_count=sum(r.rank_changes_count for r in reports),
        promoted_new_or_low_citation_count=sum(r.promoted_new_or_low_citation_count for r in reports),
        explanation="按基线和引用争议分别统计各候选列表中的名次变化。" if reports else "没有待排序的候选列表。")


class EvidenceAuditEngine(EvidenceEngineProtocol):
    def __init__(self, config: EngineConfig | None = None, transport: httpx.BaseTransport | None = None,
                 cases_dir: Path = ROOT / "data" / "cases"):
        self.config = config or EngineConfig.from_env()
        self.client = StructuredClient(self.config, transport)
        self.retriever = AcademicRetriever(self.config, transport)
        self.cases_dir = cases_dir

    def run_audit(self, request: AuditRequest, on_progress: Optional[ProgressCallback] = None) -> AuditResult:
        start, modes = monotonic(), []
        ethics = request.ethics_config
        with stage(1, on_progress):
            original, review_original, title, cutoff = materials(request, self.cases_dir)
            private, privacy = sanitize_privacy([original, review_original, title], ethics.enable_privacy_sanitization)
            (paper, review, title), alert = shield_documents(private, ethics.enable_prompt_injection_shield, 2)
            title = title.strip() or "待核查论文"
            blocked = privacy.deanonymization_blocked or alert.action_taken == "blocked"
        with stage(2, on_progress, blocked):
            extracted = Extraction(profile=StudyProfile(), claims=[])
            if not blocked:
                extraction = extract_claims(paper, review, request.dispute_type, self.client)
                extracted = extraction.value
                modes.append(extraction.mode)
        with stage(3, on_progress, blocked):
            primary, secondary = search_directions(extracted, ethics.enable_bidirectional_neutrality)
            named = tuple(t for claim in extracted.claims for t in claim.targets)
            papers = []
            if extracted.claims:
                unavailable = set()
                found = (self.retriever.search(primary, unavailable=unavailable, cutoff=cutoff, named_works=named)
                         + self.retriever.search(secondary, unavailable=unavailable, cutoff=cutoff, named_works=named))
                papers = [p for p in deduplicate(found) if not names_work(title, p)]
                papers = safe_literature(papers, ethics, privacy, alert, cutoff)
            by_id = {p.paper_id: p for p in papers}
        with stage(4, on_progress, blocked):
            enriched, matches = enrich_public_profiles(self.client, paper, papers, named)
            if enriched:
                modes.append(enriched.mode)
            ranked, fairness = comparison_lists(extracted, papers, cutoff, ethics.enable_fairness_rerank, matches)
        with stage(5, on_progress):
            book = EvidenceBook(sources={("target_paper", title): SourceText(original, paper),
                                         ("review_comment", "审稿意见"): SourceText(review_original, review)})
            condition_ids = []
            if not blocked:
                conditions = [*extracted.profile.tasks, *extracted.profile.methods, *extracted.profile.datasets,
                              *extracted.profile.protocols, *extracted.profile.baselines]
                for text, _ in passages(paper):
                    if any(term.casefold() in text.casefold() for term in conditions):
                        condition_ids.append(book.input_quote("target_paper", title, text[:500]))
                    if len(condition_ids) >= 6:
                        break
            verdicts, contexts = [], {}
            for index, claim in enumerate(extracted.claims, 1):
                per_claim = ranked[claim.dispute_type]
                verdict, ctx = assess_claim(index, claim, extracted.profile, title, by_id, per_claim,
                                            book, condition_ids, matches)
                verdicts.append(verdict)
                contexts[verdict.claim_id] = ctx
            verdicts, anchors, downgraded = ground_verdicts(verdicts, book.anchors, book.sources,
                                                             ethics.enable_strict_evidence_anchor)
        with stage(6, on_progress):
            refinement = refine_verdicts(self.client, verdicts, anchors, contexts, cutoff)
            if refinement:
                modes.extend(r.mode for r in refinement)
                verdicts, anchors, final_downgrades = ground_verdicts(verdicts, anchors, book.sources,
                                                                       ethics.enable_strict_evidence_anchor)
                downgraded += final_downgrades
            supporting = {i for v in verdicts for i in v.supporting_anchor_ids}
            opposing = {i for v in verdicts for i in v.opposing_anchor_ids}
            for a in anchors:
                if a.anchor_id in supporting | opposing:
                    a.stance = ("neutral" if a.anchor_id in supporting & opposing
                                else "supporting" if a.anchor_id in supporting else "opposing")
            neutrality = balance(verdicts, anchors, bool(extracted.claims and primary and secondary))
            report = accountability(verdicts, neutrality, fairness, privacy, alert,
                                    len(anchors), downgraded, ethics.enable_human_review_gate)
            status = "abstained" if all(v.verdict == "abstained_insufficient_evidence" for v in verdicts) else "completed"
            model = self.config.model if "online" in modes else "local-rules"
            if "fallback" in modes:
                model += f" (fallback from {self.config.model})" if "online" not in modes else " + local-rules"
            return AuditResult(
                audit_id="audit_" + uuid4().hex, session_id=request.session_id or "sess_" + uuid4().hex,
                case_id=request.case_id, paper_title=title, submission_cutoff_date=cutoff,
                status="blocked_by_ethics" if blocked else status, verdicts=verdicts, evidence_anchors=anchors,
                ethics_report=report, elapsed_ms=round((monotonic() - start) * 1000), model_name=model, created_at=now(),
            )
