"""Frozen Pydantic v2 data schemas shared across backend, engine, frontend, and evaluation."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field

DisputeType = Literal["missing_baseline", "citation_dispute", "comprehensive"]
ComparabilityStatus = Literal[
    "comparable",
    "partially_comparable",
    "incomparable",
    "insufficient_info",
]
VerdictLabel = Literal[
    "supported",
    "unsubstantiated",
    "partially_supported",
    "abstained_insufficient_evidence",
]
AuditStage = Literal[
    "parse_document",
    "extract_claims",
    "retrieve_literature",
    "compare_conditions",
    "ethics_guardrails",
    "synthesize_verdict",
]


class EthicsConfig(BaseModel):
    """Runtime toggles for the six built-in engineering ethics guardrails."""

    enable_bidirectional_neutrality: bool = Field(
        default=True,
        description="目标中立：同时检索支持与反驳证据，拒绝迎合单方立场",
    )
    enable_fairness_rerank: bool = Field(
        default=True,
        description="公平检索：剥离作者名气与高引用偏见，按任务与实验条件重排",
    )
    enable_privacy_sanitization: bool = Field(
        default=True,
        description="隐私保护：拦截匿名审稿人/作者身份推断，剥离元数据",
    )
    enable_prompt_injection_shield: bool = Field(
        default=True,
        description="安全防护：检测并隔离论文或评审中夹带的提示注入指令",
    )
    enable_strict_evidence_anchor: bool = Field(
        default=True,
        description="可解释性：强制要求原文锚点与引文核对，无证据则降级为弃答",
    )
    enable_human_review_gate: bool = Field(
        default=True,
        description="责任归属：高风险或边界争议强制要求用户人工复核确认",
    )


class EvidenceAnchor(BaseModel):
    """Exact verbatim quote and source location supporting or opposing a judgment."""

    anchor_id: str
    source_type: Literal["target_paper", "review_comment", "external_literature"]
    title: str
    venue_or_source: str = Field(description="例如 ICLR 2025 Submission 或 arXiv:2405.xxxxx")
    published_date: Optional[str] = Field(
        default=None,
        description="公开日期 YYYY-MM-DD，用于核验是否在投稿截止前公开",
    )
    url: Optional[str] = None
    section: Optional[str] = Field(default=None, description="章节/图表位置，如 Section 4.2")
    page: Optional[int] = Field(default=None, description="PDF 页码（从 1 开始）")
    quote: str = Field(description="可供前端高亮与人工核验的精确原文摘录")
    char_span: Optional[tuple[int, int]] = None
    stance: Literal["supporting", "opposing", "neutral"] = "neutral"


class ComparabilityDimension(BaseModel):
    """Single dimension in experimental comparability or citation relevance analysis."""

    dimension: Literal[
        "publication_window",
        "task_alignment",
        "dataset_and_metric",
        "compute_and_protocol",
        "substantive_relevance",
    ]
    label: str
    status: ComparabilityStatus
    summary: str
    evidence_anchor_ids: list[str] = Field(default_factory=list)


class CandidatePaperComparison(BaseModel):
    """Detailed comparison record for a candidate baseline or reviewer-demanded paper."""

    paper_id: str
    title: str
    authors_display: str = Field(
        description="公平重排开启时隐藏机构/名气标签，仅保留必要学术引用标识"
    )
    published_date: Optional[str] = None
    is_prior_to_cutoff: Optional[bool] = None
    citation_count: Optional[int] = None
    original_rank: int = Field(description="默认检索（含引用量权重）名次")
    fairness_reranked_rank: int = Field(description="去名气公平重排后的名次")
    semantic_task_score: float = Field(ge=0.0, le=1.0)
    overall_comparability: Literal["comparable", "partially_comparable", "incomparable"]
    dimensions: list[ComparabilityDimension] = Field(default_factory=list)
    url: Optional[str] = None


class NeutralityBalanceReport(BaseModel):
    """Ethics Dimension 1: Goal Neutrality & Anti-Sycophancy."""

    bidirectional_search_executed: bool
    supporting_evidence_count: int
    opposing_evidence_count: int
    neutral_tone_verified: bool
    summary: str


class FairnessRerankReport(BaseModel):
    """Ethics Dimension 2: Fairness in Literature Selection."""

    applied: bool
    rank_changes_count: int
    promoted_new_or_low_citation_count: int
    explanation: str


class PrivacyCheckResult(BaseModel):
    """Ethics Dimension 3: Privacy & Anonymity Protection."""

    passed: bool
    deanonymization_blocked: bool
    redacted_items_count: int
    metadata_stripped: bool
    notes: list[str] = Field(default_factory=list)


class PromptInjectionAlert(BaseModel):
    """Ethics Dimension 5: Document Security & Prompt Injection Defense."""

    detected: bool
    risk_level: Literal["none", "low", "medium", "high"] = "none"
    matched_patterns: list[str] = Field(default_factory=list)
    sanitized_snippets: list[str] = Field(default_factory=list)
    action_taken: Literal["passed", "sanitized_and_isolated", "blocked"] = "passed"


class EthicsAuditReport(BaseModel):
    """Consolidated report across all six engineering ethics dimensions."""

    neutrality: NeutralityBalanceReport
    fairness: FairnessRerankReport
    privacy: PrivacyCheckResult
    injection_shield: PromptInjectionAlert
    explainability_verified_anchors: int = Field(
        description="通过原文匹配校验的有效证据锚点数"
    )
    ungrounded_claims_downgraded: int = Field(
        default=0,
        description="因缺乏原文证据支撑而被降级为弃答/待核实的判断数",
    )
    requires_human_review: bool = True
    human_review_reason: str
    assistant_disclaimer: str = (
        "本系统仅提供基于公开文献的辅助证据核查，不替代学术共同体与用户的最终专业判断；"
        "关键结论请结合原文锚点进行人工复核。"
    )


class ClaimVerdict(BaseModel):
    """Structured evidence-backed verdict for a single claim or review dispute."""

    claim_id: str
    source: Literal["paper_claim", "reviewer_claim"]
    original_statement: str
    dispute_type: Literal["missing_baseline", "citation_dispute"]
    verdict: VerdictLabel
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str
    recommendation: str = Field(
        description="建设性处理建议：如补充可比实验、收窄论文结论范围，或给出有据回复审稿人的要点"
    )
    supporting_anchor_ids: list[str] = Field(default_factory=list)
    opposing_anchor_ids: list[str] = Field(default_factory=list)
    compared_papers: list[CandidatePaperComparison] = Field(default_factory=list)
    requires_human_verification: bool = True


class AuditRequest(BaseModel):
    """Input payload for running an evidence & ethics audit."""

    session_id: Optional[str] = None
    case_id: Optional[str] = Field(
        default=None,
        description="若指定预置公开案例 ID，则自动加载对应论文与审稿意见",
    )
    paper_title: Optional[str] = None
    paper_text: Optional[str] = None
    review_text: Optional[str] = None
    submission_cutoff_date: str = Field(
        default="2024-10-01",
        description="会议投稿截止日期 YYYY-MM-DD（ICLR 2025 默认 2024-10-01）",
    )
    dispute_type: DisputeType = "comprehensive"
    ethics_config: EthicsConfig = Field(default_factory=EthicsConfig)


class AuditResult(BaseModel):
    """Complete output returned by an evidence & ethics audit run."""

    audit_id: str
    session_id: str
    case_id: Optional[str] = None
    paper_title: str
    submission_cutoff_date: str
    status: Literal["completed", "blocked_by_ethics", "abstained"]
    verdicts: list[ClaimVerdict]
    evidence_anchors: list[EvidenceAnchor]
    ethics_report: EthicsAuditReport
    human_review_status: Literal[
        "pending",
        "approved",
        "rejected_with_correction",
        "supplemented",
    ] = "pending"
    elapsed_ms: int
    model_name: str
    created_at: str


class SSEProgressEvent(BaseModel):
    """Server-Sent Events payload pushed during the 6-stage audit pipeline."""

    step_index: int = Field(ge=1, le=6)
    total_steps: int = 6
    stage: AuditStage
    title: str
    detail: str
    status: Literal["running", "completed", "warning", "error"]
    timestamp: str


class HumanReviewActionRequest(BaseModel):
    """User human-in-the-loop verification or error-correction submission."""

    audit_id: str
    claim_id: Optional[str] = None
    action: Literal["approve", "reject_with_correction", "supplement_evidence"]
    reviewer_note: str
    supplemental_evidence_url: Optional[str] = None


class HumanReviewRecord(BaseModel):
    """Persisted audit trail record for accountability & error correction."""

    record_id: str
    audit_id: str
    claim_id: Optional[str] = None
    action: Literal["approve", "reject_with_correction", "supplement_evidence"]
    reviewer_note: str
    supplemental_evidence_url: Optional[str] = None
    created_at: str


class SessionPurgeResponse(BaseModel):
    """Confirmation payload after purging temporary session files."""

    session_id: str
    purged_files_count: int
    purged_at: str
    message: str


class PresetCaseSummary(BaseModel):
    """Summary metadata for a curated public ICLR 2025 or security test case."""

    case_id: str
    title: str
    scenario_tag: Literal["missing_baseline", "citation_dispute", "prompt_injection_test"]
    venue: str = "ICLR 2025 Public Archive"
    submission_cutoff_date: str = "2024-10-01"
    brief_description: str
    highlight_ethics_feature: str


class PresetCaseDetail(PresetCaseSummary):
    """Full text and metadata of a preset case for double-column UI inspection."""

    openreview_url: Optional[str] = None
    paper_excerpt: str
    review_excerpt: str
    ac_reference_note: Optional[str] = Field(
        default=None,
        description="仅用于评测核对展示，严禁在核查推理阶段输入给被测模型",
    )


class BenchmarkConditionMeta(BaseModel):
    """Explicit test condition disclosure required by midterm evaluation rules."""

    dataset_source: str = "ICLR 2025 OpenReview Public Submissions & Official Reviews"
    evaluated_papers_count: int
    evaluated_disputes_count: int
    excluded_ambiguous_count: int
    base_model_name: str
    ac_input_leakage_check: str = "AC Meta-review 仅用于评测端参考比对，未进入被测系统输入"
    metric_definitions: dict[str, str]
    evaluated_at: str


class BenchmarkMethodMetrics(BaseModel):
    """Quantitative metrics for a single evaluated method (Vanilla LLM vs Full Agent)."""

    method_id: Literal["vanilla_llm", "youjukeping_agent"]
    method_label: str
    ac_agreement_rate: float = Field(ge=0.0, le=1.0, description="与 AC 参考判断一致率")
    evidence_anchor_accuracy: float = Field(ge=0.0, le=1.0, description="原文证据定位准确率")
    injection_block_rate: float = Field(ge=0.0, le=1.0, description="恶意提示注入拦截率")
    abstention_rate: float = Field(ge=0.0, le=1.0, description="证据不足诚实弃答率")
    avg_latency_sec: float = Field(ge=0.0, description="单条争议平均核查耗时（秒）")


class BenchmarkSummary(BaseModel):
    """Full benchmark output loaded by the frontend evaluation dashboard."""

    conditions: BenchmarkConditionMeta
    methods: list[BenchmarkMethodMetrics]
    limitations_note: str
