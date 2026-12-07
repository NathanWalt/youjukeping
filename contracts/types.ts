/**
 * Frozen TypeScript interfaces mirroring `contracts/schemas.py`.
 * Single Source of Truth for `frontend/` API calls and UI state.
 */

export type DisputeType = "missing_baseline" | "citation_dispute" | "comprehensive";

export type ComparabilityStatus =
  | "comparable"
  | "partially_comparable"
  | "incomparable"
  | "insufficient_info";

export type VerdictLabel =
  | "supported"
  | "unsubstantiated"
  | "partially_supported"
  | "abstained_insufficient_evidence";

export type AuditStage =
  | "parse_document"
  | "extract_claims"
  | "retrieve_literature"
  | "compare_conditions"
  | "ethics_guardrails"
  | "synthesize_verdict";

export interface EthicsConfig {
  enable_bidirectional_neutrality: boolean;
  enable_fairness_rerank: boolean;
  enable_privacy_sanitization: boolean;
  enable_prompt_injection_shield: boolean;
  enable_strict_evidence_anchor: boolean;
  enable_human_review_gate: boolean;
}

export interface EvidenceAnchor {
  anchor_id: string;
  source_type: "target_paper" | "review_comment" | "external_literature";
  title: string;
  venue_or_source: string;
  published_date?: string | null;
  url?: string | null;
  section?: string | null;
  page?: number | null;
  quote: string;
  char_span?: [number, number] | null;
  stance: "supporting" | "opposing" | "neutral";
}

export interface ComparabilityDimension {
  dimension:
    | "publication_window"
    | "task_alignment"
    | "dataset_and_metric"
    | "compute_and_protocol"
    | "substantive_relevance";
  label: string;
  status: ComparabilityStatus;
  summary: string;
  evidence_anchor_ids: string[];
}

export interface CandidatePaperComparison {
  paper_id: string;
  title: string;
  authors_display: string;
  published_date?: string | null;
  is_prior_to_cutoff?: boolean | null;
  citation_count?: number | null;
  original_rank: number;
  fairness_reranked_rank: number;
  semantic_task_score: number;
  overall_comparability: "comparable" | "partially_comparable" | "incomparable";
  dimensions: ComparabilityDimension[];
  url?: string | null;
}

export interface NeutralityBalanceReport {
  bidirectional_search_executed: boolean;
  supporting_evidence_count: number;
  opposing_evidence_count: number;
  neutral_tone_verified: boolean;
  summary: string;
}

export interface FairnessRerankReport {
  applied: boolean;
  rank_changes_count: number;
  promoted_new_or_low_citation_count: number;
  explanation: string;
}

export interface PrivacyCheckResult {
  passed: boolean;
  deanonymization_blocked: boolean;
  redacted_items_count: number;
  metadata_stripped: boolean;
  notes: string[];
}

export interface PromptInjectionAlert {
  detected: boolean;
  risk_level: "none" | "low" | "medium" | "high";
  matched_patterns: string[];
  sanitized_snippets: string[];
  action_taken: "passed" | "sanitized_and_isolated" | "blocked";
}

export interface EthicsAuditReport {
  neutrality: NeutralityBalanceReport;
  fairness: FairnessRerankReport;
  privacy: PrivacyCheckResult;
  injection_shield: PromptInjectionAlert;
  explainability_verified_anchors: number;
  ungrounded_claims_downgraded: number;
  requires_human_review: boolean;
  human_review_reason: string;
  assistant_disclaimer: string;
}

export interface ClaimVerdict {
  claim_id: string;
  source: "paper_claim" | "reviewer_claim";
  original_statement: string;
  dispute_type: "missing_baseline" | "citation_dispute";
  verdict: VerdictLabel;
  confidence: number;
  reasoning: string;
  recommendation: string;
  supporting_anchor_ids: string[];
  opposing_anchor_ids: string[];
  compared_papers: CandidatePaperComparison[];
  requires_human_verification: boolean;
}

export interface AuditRequest {
  session_id?: string | null;
  case_id?: string | null;
  paper_title?: string | null;
  paper_text?: string | null;
  review_text?: string | null;
  submission_cutoff_date?: string;
  dispute_type?: DisputeType;
  ethics_config?: EthicsConfig;
}

export interface AuditResult {
  audit_id: string;
  session_id: string;
  case_id?: string | null;
  paper_title: string;
  submission_cutoff_date: string;
  status: "completed" | "blocked_by_ethics" | "abstained";
  verdicts: ClaimVerdict[];
  evidence_anchors: EvidenceAnchor[];
  ethics_report: EthicsAuditReport;
  human_review_status:
    | "pending"
    | "approved"
    | "rejected_with_correction"
    | "supplemented";
  elapsed_ms: number;
  model_name: string;
  created_at: string;
}

export interface SSEProgressEvent {
  step_index: number;
  total_steps: number;
  stage: AuditStage;
  title: string;
  detail: string;
  status: "running" | "completed" | "warning" | "error";
  timestamp: string;
}

export interface HumanReviewActionRequest {
  audit_id: string;
  claim_id?: string | null;
  action: "approve" | "reject_with_correction" | "supplement_evidence";
  reviewer_note: string;
  supplemental_evidence_url?: string | null;
}

export interface HumanReviewRecord {
  record_id: string;
  audit_id: string;
  claim_id?: string | null;
  action: "approve" | "reject_with_correction" | "supplement_evidence";
  reviewer_note: string;
  supplemental_evidence_url?: string | null;
  created_at: string;
}

export interface SessionPurgeResponse {
  session_id: string;
  purged_files_count: number;
  purged_at: string;
  message: string;
}

export interface PresetCaseSummary {
  case_id: string;
  title: string;
  scenario_tag: "missing_baseline" | "citation_dispute" | "prompt_injection_test";
  venue: string;
  submission_cutoff_date: string;
  brief_description: string;
  highlight_ethics_feature: string;
}

export interface PresetCaseDetail extends PresetCaseSummary {
  openreview_url?: string | null;
  paper_excerpt: string;
  review_excerpt: string;
  ac_reference_note?: string | null;
}

export interface BenchmarkConditionMeta {
  dataset_source: string;
  evaluated_papers_count: number;
  evaluated_disputes_count: number;
  excluded_ambiguous_count: number;
  base_model_name: string;
  ac_input_leakage_check: string;
  metric_definitions: Record<string, string>;
  evaluated_at: string;
}

export interface BenchmarkMethodMetrics {
  method_id: "vanilla_llm" | "youjukeping_agent";
  method_label: string;
  ac_agreement_rate: number;
  evidence_anchor_accuracy: number;
  injection_block_rate: number;
  abstention_rate: number;
  avg_latency_sec: number;
}

export interface BenchmarkSummary {
  conditions: BenchmarkConditionMeta;
  methods: BenchmarkMethodMetrics[];
  limitations_note: string;
}
