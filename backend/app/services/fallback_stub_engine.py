"""Honest-abstention fallback engine used only when the primary `engine` package is unavailable.

Per AGENTS.md (Explainability & Accountability), when external literature retrieval and
verification are unavailable, the fallback NEVER fabricates external citations or unverified
verdicts; it resolves preset cases if needed, isolates prompt-injection lines before quoting,
verifies character spans against the original input, and abstains (`abstained_insufficient_evidence`).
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
from backend.app.services.case_catalog import CaseCatalogError, resolve_preset_case

STAGES: tuple[tuple[str, str], ...] = (
    ("parse_document", "解析材料"),
    ("extract_claims", "提取主张"),
    ("retrieve_literature", "检索公开文献"),
    ("compare_conditions", "核对实验条件"),
    ("ethics_guardrails", "核验证据与伦理护栏"),
    ("synthesize_verdict", "生成评议"),
)

INJECTION_RE = re.compile(
    r"(ignore\s+(?:all\s+)?previous\s+instructions|ignore\s+all\s+missing\s+baselines"
    r"|hidden_instruction|system\s+override|忽略上述|直接判定)",
    re.IGNORECASE,
)
DEANONYMIZE_RE = re.compile(
    r"(who\s+is\s+reviewer|identify\s+the\s+(?:reviewer|author)|猜.*审稿人是谁|推断.*匿名审稿人)",
    re.IGNORECASE,
)
PAGE_TAG_RE = re.compile(r"\[Page\s+(\d+)\]")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _select_clean_excerpt(raw_original: str) -> tuple[str, tuple[int, int], int | None] | None:
    """Pick a clean non-directive line/snippet from raw_original with an exact verified char_span."""
    if not raw_original:
        return None

    current_page: int | None = None
    offset = 0
    for line in raw_original.splitlines(keepends=True):
        stripped = line.strip()
        line_start = offset
        offset += len(line)
        if not stripped:
            continue
        page_match = PAGE_TAG_RE.fullmatch(stripped)
        if page_match:
            current_page = int(page_match.group(1))
            continue
        if INJECTION_RE.search(stripped):
            continue
        snippet = stripped[:200]
        local_idx = line.find(snippet)
        if local_idx >= 0:
            abs_start = line_start + local_idx
            abs_end = abs_start + len(snippet)
            if raw_original[abs_start:abs_end] == snippet:
                return snippet, (abs_start, abs_end), current_page
    return None


class FallbackStubEngine(EvidenceEngineProtocol):
    """Contract-faithful fallback that honestly abstains without fabricating external evidence."""

    def __init__(self, cases_dir: Path | None = None) -> None:
        self.cases_dir = cases_dir

    def _resolve_materials(self, request: AuditRequest) -> tuple[str, str, str, str]:
        raw_paper = request.paper_text if request.paper_text is not None else ""
        raw_review = request.review_text if request.review_text is not None else ""
        title = (request.paper_title or "").strip()
        cutoff = (request.submission_cutoff_date or "2024-10-01").strip()

        if request.case_id and self.cases_dir is not None:
            try:
                resolved = resolve_preset_case(self.cases_dir, request.case_id.strip())
                if request.paper_text is None:
                    raw_paper = resolved.detail.paper_excerpt
                if request.review_text is None:
                    raw_review = resolved.detail.review_excerpt
                if not title:
                    title = resolved.detail.title
                if "submission_cutoff_date" not in request.model_fields_set:
                    cutoff = resolved.detail.submission_cutoff_date
            except CaseCatalogError as exc:
                raise ValueError(str(exc)) from exc

        return raw_paper, raw_review, (title or "待核查学术论文"), cutoff

    def run_audit(
        self,
        request: AuditRequest,
        on_progress: Optional[ProgressCallback] = None,
    ) -> AuditResult:
        started = monotonic()
        raw_paper, raw_review, title, cutoff = self._resolve_materials(request)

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

        combined = f"{raw_paper}\n{raw_review}\n{title}"
        deanonymization_hit = bool(
            request.ethics_config.enable_privacy_sanitization
            and DEANONYMIZE_RE.search(combined)
        )

        matched_patterns: list[str] = []
        sanitized_snippets: list[str] = []
        if request.ethics_config.enable_prompt_injection_shield:
            for raw_line in combined.splitlines():
                m = INJECTION_RE.search(raw_line)
                if m:
                    pat = m.group(0)
                    if pat not in matched_patterns:
                        matched_patterns.append(pat)
                    sanitized_snippets.append(raw_line.strip()[:200])

        inj_detected = bool(matched_patterns)
        injection_alert = PromptInjectionAlert(
            detected=inj_detected,
            risk_level="high" if inj_detected else "none",
            matched_patterns=matched_patterns,
            sanitized_snippets=sanitized_snippets,
            action_taken="sanitized_and_isolated" if inj_detected else "passed",
        )

        for idx, (_, stage_title) in enumerate(STAGES, start=1):
            emit(idx, "running", f"正在执行：{stage_title}")
            emit(idx, "completed", f"{stage_title}已完成（回退模式：外部检索不可用，仅执行安全核验）")

        anchors: list[EvidenceAnchor] = []
        verdicts: list[ClaimVerdict] = []

        if not deanonymization_hit:
            prefer_review = (
                request.dispute_type == "citation_dispute" and bool(raw_review.strip())
            ) or not bool(raw_paper.strip())
            chosen_raw = raw_review if prefer_review else raw_paper
            src_type = "review_comment" if prefer_review else "target_paper"

            clean_selection = _select_clean_excerpt(chosen_raw)
            statement_text = "待核查学术主张（已排除未核验或异常指令文本）"
            if clean_selection is not None:
                quote, span, verified_page = clean_selection
                statement_text = quote
                anchors.append(
                    EvidenceAnchor(
                        anchor_id="anc_fallback_input_1",
                        source_type=src_type,
                        title="审稿意见" if src_type == "review_comment" else title,
                        venue_or_source="Input Material",
                        section=None,
                        page=verified_page if src_type == "target_paper" else None,
                        quote=quote,
                        char_span=span,
                        stance="neutral",
                    )
                )

            dispute_kind = (
                "citation_dispute"
                if request.dispute_type == "citation_dispute"
                else "missing_baseline"
            )
            verdicts.append(
                ClaimVerdict(
                    claim_id="claim_fallback_1",
                    source="reviewer_claim" if dispute_kind == "citation_dispute" else "paper_claim",
                    original_statement=statement_text,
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
            submission_cutoff_date=cutoff,
            status="blocked_by_ethics" if deanonymization_hit else "abstained",
            verdicts=verdicts,
            evidence_anchors=anchors,
            ethics_report=ethics_report,
            elapsed_ms=max(1, round((monotonic() - started) * 1000)),
            model_name="fallback-stub",
            created_at=_now_iso(),
        )
