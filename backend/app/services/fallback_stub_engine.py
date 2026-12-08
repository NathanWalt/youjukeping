"""Honest-abstention fallback engine used only when the primary `engine` package is unavailable.

Per AGENTS.md (Explainability & Accountability), when external literature retrieval and
verification are unavailable, the fallback NEVER fabricates external citations or unverified
verdicts; it records verbatim input anchors (if present), applies prompt-injection and privacy
checks, and abstains (`abstained_insufficient_evidence`).
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import secrets
from time import monotonic
from typing import Optional

from contracts.engine_protocol import EvidenceEngineProtocol, ProgressCallback
from contracts.schemas import (
    AuditRequest,
    AuditResult,
    ClaimVerdict,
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
DEANONYMIZE_RE = re.compile(
    r"(who\s+is\s+reviewer|identify\s+the\s+(?:reviewer|author)|猜.*审稿人是谁|推断.*匿名审稿人)",
    re.IGNORECASE,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class FallbackStubEngine(EvidenceEngineProtocol):
    """Contract-faithful fallback that honestly abstains without fabricating external evidence."""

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

        combined = f"{paper_text}\n{review_text}\n{title}"
        deanonymization_hit = bool(
            request.ethics_config.enable_privacy_sanitization
            and DEANONYMIZE_RE.search(combined)
        )
        inj_match = (
            INJECTION_RE.search(combined)
            if request.ethics_config.enable_prompt_injection_shield
            else None
        )

        injection_alert = PromptInjectionAlert(
            detected=bool(inj_match),
            risk_level="high" if inj_match else "none",
            matched_patterns=[inj_match.group(0)] if inj_match else [],
            sanitized_snippets=[inj_match.group(0)] if inj_match else [],
            action_taken="sanitized_and_isolated" if inj_match else "passed",
        )

        for idx, (_, stage_title) in enumerate(STAGES, start=1):
            emit(idx, "running", f"正在执行：{stage_title}")
            emit(idx, "completed", f"{stage_title}已完成（回退模式：外部检索不可用，仅执行安全核验）")

        anchors: list[EvidenceAnchor] = []
        verdicts: list[ClaimVerdict] = []

        if not deanonymization_hit:
            raw_source = review_text if request.dispute_type == "citation_dispute" and review_text else (paper_text or review_text)
            verbatim_quote = raw_source[:200].strip()
            anchor_ids: list[str] = []
            if verbatim_quote:
                src_type = (
                    "review_comment"
                    if (request.dispute_type == "citation_dispute" and review_text) or not paper_text
                    else "target_paper"
                )
                anc = EvidenceAnchor(
                    anchor_id="anc_fallback_input_1",
                    source_type=src_type,
                    title="审稿意见" if src_type == "review_comment" else title,
                    venue_or_source="Input Material",
                    section="Submitted Excerpt",
                    page=1,
                    quote=verbatim_quote,
                    char_span=(0, len(verbatim_quote)),
                    stance="neutral",
                )
                anchors.append(anc)
                anchor_ids.append(anc.anchor_id)

            dispute_kind = (
                "citation_dispute"
                if request.dispute_type == "citation_dispute"
                else "missing_baseline"
            )
            verdicts.append(
                ClaimVerdict(
                    claim_id="claim_fallback_1",
                    source="reviewer_claim" if dispute_kind == "citation_dispute" else "paper_claim",
                    original_statement=verbatim_quote or "待核查学术主张",
                    dispute_type=dispute_kind,
                    verdict="abstained_insufficient_evidence",
                    confidence=0.0,
                    reasoning="当前处于离线回退桩模式，未连接外部公开文献检索与核验引擎，系统拒绝编造外部引文并诚实弃答。",
                    recommendation="请启用真实证据核查引擎后重新核验，或由研究者手动检索公开文献核对时间窗口与实验条件。",
                    supporting_anchor_ids=[],
                    opposing_anchor_ids=[],
                    compared_papers=[],
                    requires_human_verification=True,
                )
            )

        ethics_report = EthicsAuditReport(
            neutrality=NeutralityBalanceReport(
                bidirectional_search_executed=False,
                supporting_evidence_count=0,
                opposing_evidence_count=0,
                neutral_tone_verified=True,
                summary="回退模式未执行外部文献检索，未输出任何倾向性判断。",
            ),
            fairness=FairnessRerankReport(
                applied=False,
                rank_changes_count=0,
                promoted_new_or_low_citation_count=0,
                explanation="回退模式无外部候选文献列表可供重排。",
            ),
            privacy=PrivacyCheckResult(
                passed=not deanonymization_hit,
                deanonymization_blocked=deanonymization_hit,
                redacted_items_count=0,
                metadata_stripped=False,
                notes=(
                    ["已拦截推断匿名审稿人或作者身份的请求。"]
                    if deanonymization_hit
                    else ["未执行任何匿名审稿人或作者身份推断。"]
                ),
            ),
            injection_shield=injection_alert,
            explainability_verified_anchors=len(anchors),
            ungrounded_claims_downgraded=len(verdicts),
            requires_human_review=True,
            human_review_reason="回退模式缺少已核验外部文献证据，必须由研究者人工复核。",
        )

        return AuditResult(
            audit_id=f"audit_{secrets.token_hex(16)}",
            session_id=request.session_id or f"sess_{secrets.token_hex(16)}",
            case_id=request.case_id,
            paper_title=title,
            submission_cutoff_date=request.submission_cutoff_date,
            status="blocked_by_ethics" if deanonymization_hit else "abstained",
            verdicts=verdicts,
            evidence_anchors=anchors,
            ethics_report=ethics_report,
            elapsed_ms=max(1, round((monotonic() - started) * 1000)),
            model_name="fallback-stub",
            created_at=_now_iso(),
        )
