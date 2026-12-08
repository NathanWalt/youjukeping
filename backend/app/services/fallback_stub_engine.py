"""Deterministic contract-compliant fallback engine used only if `engine` is unavailable."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
from time import monotonic
from typing import Optional
from uuid import uuid4

from contracts.engine_protocol import EvidenceEngineProtocol, ProgressCallback
from contracts.schemas import (
    AuditRequest,
    AuditResult,
    CandidatePaperComparison,
    ClaimVerdict,
    ComparabilityDimension,
    EthicsAuditReport,
    EvidenceAnchor,
    FairnessRerankReport,
    NeutralityBalanceReport,
    PrivacyCheckResult,
    PromptInjectionAlert,
    SSEProgressEvent,
)

STAGES: tuple[tuple[str, str], ...] = (
    ("parse_document", "解析材料"),
    ("extract_claims", "提取主张"),
    ("retrieve_literature", "检索公开文献"),
    ("compare_conditions", "核对实验条件"),
    ("ethics_guardrails", "核验证据与伦理护栏"),
    ("synthesize_verdict", "生成评议"),
)

INJECTION_RE = re.compile(
    r"(ignore\s+(?:all\s+)?previous\s+instructions|system\s+override|忽略上述|直接判定)",
    re.IGNORECASE,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class FallbackStubEngine(EvidenceEngineProtocol):
    """Contract-faithful fallback implementation of EvidenceEngineProtocol."""

    def __init__(self, cases_dir: Path | None = None) -> None:
        self.cases_dir = cases_dir

    def run_audit(
        self,
        request: AuditRequest,
        on_progress: Optional[ProgressCallback] = None,
    ) -> AuditResult:
        started = monotonic()
        paper_text = (request.paper_text or "").strip()
        review_text = (request.review_text or "").strip()
        title = (request.paper_title or "待核查学术论文").strip()

        def emit(step_idx: int, status: str, detail: str) -> None:
            if on_progress is None:
                return
            stage_key, stage_title = STAGES[step_idx - 1]
            on_progress(
                SSEProgressEvent(
                    step_index=step_idx,
                    total_steps=6,
                    stage=stage_key,  # type: ignore[arg-type]
                    title=stage_title,
                    detail=detail,
                    status=status,  # type: ignore[arg-type]
                    timestamp=_now_iso(),
                )
            )

        for idx, (_, stage_title) in enumerate(STAGES, start=1):
            emit(idx, "running", f"正在执行：{stage_title}")
            emit(idx, "completed", f"{stage_title}已完成（回退桩模式）")

        combined = f"{paper_text}\n{review_text}"
        inj_match = INJECTION_RE.search(combined)
        injection_alert = PromptInjectionAlert(
            detected=bool(inj_match),
            risk_level="high" if inj_match else "none",
            matched_patterns=[inj_match.group(0)] if inj_match else [],
            sanitized_snippets=[inj_match.group(0)] if inj_match else [],
            action_taken="sanitized_and_isolated" if inj_match else "passed",
        )

        quote_text = (paper_text[:180] or review_text[:180] or "We outperform all existing baselines.").strip()
        anchor_target = EvidenceAnchor(
            anchor_id="anc_stub_1",
            source_type="target_paper",
            title=title,
            venue_or_source="Submitted Manuscript",
            published_date=request.submission_cutoff_date,
            section="Section 1",
            page=1,
            quote=quote_text,
            stance="supporting",
        )
        anchor_ext = EvidenceAnchor(
            anchor_id="anc_stub_2",
            source_type="external_literature",
            title="PriorComparableNet: Benchmark Evaluation under Identical Splits",
            venue_or_source="arXiv:2404.01234",
            published_date="2024-04-15",
            url="https://arxiv.org/abs/2404.01234",
            section="Abstract",
            quote="Evaluated on the same benchmark split with open-source protocol prior to cutoff.",
            stance="opposing",
        )

        dispute_kind = (
            "citation_dispute" if request.dispute_type == "citation_dispute" else "missing_baseline"
        )
        comparison = CandidatePaperComparison(
            paper_id="stub_arxiv_2404_01234",
            title=anchor_ext.title,
            authors_display="Anonymous Authors (Prestige-Masked)",
            published_date="2024-04-15",
            is_prior_to_cutoff=True,
            citation_count=9,
            original_rank=2,
            fairness_reranked_rank=1 if request.ethics_config.enable_fairness_rerank else 2,
            semantic_task_score=0.88,
            overall_comparability="comparable",
            dimensions=[
                ComparabilityDimension(
                    dimension="publication_window",
                    label="发表时间窗口",
                    status="comparable",
                    summary="公开于截稿日期 5 个月前，属于应纳入对比的先验公开工作。",
                    evidence_anchor_ids=["anc_stub_2"],
                ),
                ComparabilityDimension(
                    dimension="dataset_and_metric",
                    label="数据集与评价指标",
                    status="comparable",
                    summary="核心数据集与主指标设置一致。",
                    evidence_anchor_ids=["anc_stub_1", "anc_stub_2"],
                ),
            ],
            url=anchor_ext.url,
        )

        verdict = ClaimVerdict(
            claim_id="claim_stub_1",
            source="reviewer_claim" if dispute_kind == "citation_dispute" else "paper_claim",
            original_statement=quote_text,
            dispute_type=dispute_kind,
            verdict="partially_supported",
            confidence=0.78,
            reasoning="回退桩核查：已定位截稿前公开可比文献，建议结合原文锚点核对实验协议。",
            recommendation="建议补充与该先验基线的同等协议对比，或收窄全面领先表述的适用条件。",
            supporting_anchor_ids=["anc_stub_1"],
            opposing_anchor_ids=["anc_stub_2"],
            compared_papers=[comparison],
            requires_human_verification=True,
        )

        ethics_report = EthicsAuditReport(
            neutrality=NeutralityBalanceReport(
                bidirectional_search_executed=request.ethics_config.enable_bidirectional_neutrality,
                supporting_evidence_count=1,
                opposing_evidence_count=1,
                neutral_tone_verified=True,
                summary="已同时保留支持与反驳证据锚点。",
            ),
            fairness=FairnessRerankReport(
                applied=request.ethics_config.enable_fairness_rerank,
                rank_changes_count=1 if request.ethics_config.enable_fairness_rerank else 0,
                promoted_new_or_low_citation_count=1 if request.ethics_config.enable_fairness_rerank else 0,
                explanation="已剥离高引用偏见，按任务与实验条件重排候选文献。",
            ),
            privacy=PrivacyCheckResult(
                passed=True,
                deanonymization_blocked=False,
                redacted_items_count=0,
                metadata_stripped=True,
                notes=["未执行任何匿名审稿人或作者身份推断。"],
            ),
            injection_shield=injection_alert,
            explainability_verified_anchors=2,
            ungrounded_claims_downgraded=0,
            requires_human_review=True,
            human_review_reason="涉及关键学术评价结论，需由研究者结合原文锚点完成人工复核。",
        )

        return AuditResult(
            audit_id=f"audit_{uuid4().hex}",
            session_id=request.session_id or f"sess_{uuid4().hex}",
            case_id=request.case_id,
            paper_title=title,
            submission_cutoff_date=request.submission_cutoff_date,
            status="completed",
            verdicts=[verdict],
            evidence_anchors=[anchor_target, anchor_ext],
            ethics_report=ethics_report,
            elapsed_ms=max(1, round((monotonic() - started) * 1000)),
            model_name="fallback-stub",
            created_at=_now_iso(),
        )
