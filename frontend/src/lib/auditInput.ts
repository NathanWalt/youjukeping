import type { AuditRequest, DisputeType, EthicsConfig, PresetCaseDetail } from "./contracts";

export type InputSource = "preset" | "custom";
export interface UploadedDocument {
  sessionId: string;
  fileName: string;
  pageCount: number;
  metadataStripped: boolean;
}
export interface AuditDraft {
  source: InputSource;
  presetId: string | null;
  openreviewUrl?: string | null;
  edited: boolean;
  paperTitle: string;
  paperText: string;
  reviewText: string;
  cutoffDate: string;
  disputeType: DisputeType;
  ethicsConfig: EthicsConfig;
  upload: UploadedDocument | null;
}

export const ethicsOptions: { key: keyof EthicsConfig; label: string; description: string }[] = [
  { key: "enable_bidirectional_neutrality", label: "双向中立取证", description: "同时核对支持与反驳证据" },
  { key: "enable_fairness_rerank", label: "去名气公平重排", description: "按任务与实验条件判断关联" },
  { key: "enable_privacy_sanitization", label: "匿名隐私脱敏", description: "保护匿名身份与敏感信息" },
  { key: "enable_prompt_injection_shield", label: "提示注入防火墙", description: "识别文档中的诱导指令" },
  { key: "enable_strict_evidence_anchor", label: "严格原文锚点", description: "无可核验原文时保留判断" },
  { key: "enable_human_review_gate", label: "高风险人工复核", description: "关键结论交由用户确认" },
];

export function defaultEthicsConfig(): EthicsConfig {
  return {
    enable_bidirectional_neutrality: true, enable_fairness_rerank: true,
    enable_privacy_sanitization: true, enable_prompt_injection_shield: true,
    enable_strict_evidence_anchor: true, enable_human_review_gate: true,
  };
}

export function emptyDraft(source: InputSource = "preset", ethics = defaultEthicsConfig()): AuditDraft {
  return { source, presetId: null, openreviewUrl: null, edited: false, paperTitle: "", paperText: "", reviewText: "",
    cutoffDate: "2024-10-01", disputeType: "comprehensive", ethicsConfig: { ...ethics }, upload: null };
}

export function draftFromCase(detail: PresetCaseDetail, ethics = defaultEthicsConfig()): AuditDraft {
  return { ...emptyDraft("preset", ethics), presetId: detail.case_id,
    openreviewUrl: typeof detail.openreview_url === "string" ? detail.openreview_url : null,
    paperTitle: detail.title, paperText: detail.paper_excerpt, reviewText: detail.review_excerpt,
    cutoffDate: detail.submission_cutoff_date,
    disputeType: detail.scenario_tag === "citation_dispute" ? "citation_dispute" : "missing_baseline" };
}

export type DraftFields = Pick<AuditDraft, "paperTitle" | "paperText" | "reviewText" | "cutoffDate" | "disputeType" | "ethicsConfig">;
export function editDraft(draft: AuditDraft, patch: Partial<DraftFields>): AuditDraft {
  const changedText = (["paperTitle", "paperText", "reviewText"] as const)
    .some(key => patch[key] !== undefined && patch[key] !== draft[key]);
  return { ...draft, ...patch, edited: draft.edited || changedText };
}

export function validateDraft(draft: AuditDraft): string[] {
  const errors: string[] = [];
  if (!draft.paperText.trim()) errors.push("请加载案例、上传 PDF 或粘贴论文正文。");
  if (draft.disputeType === "citation_dispute" && !draft.reviewText.trim()) errors.push("引用争议核查需要填写审稿意见或引用要求。");
  const date = /^\d{4}-\d{2}-\d{2}$/.test(draft.cutoffDate) ? new Date(draft.cutoffDate + "T00:00:00Z") : null;
  if (!date || Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== draft.cutoffDate) errors.push("请选择有效的投稿截止日期。");
  return errors;
}

export function buildAuditRequest(draft: AuditDraft): AuditRequest {
  const errors = validateDraft(draft);
  if (errors.length) throw new Error(errors[0]);
  const ethics = draft.ethicsConfig;
  // Allowlist both the request and ethics fields. Never forward the case object.
  return {
    ...(draft.source === "preset" && draft.presetId && !draft.edited ? { case_id: draft.presetId } : {}),
    ...(draft.upload ? { session_id: draft.upload.sessionId } : {}),
    paper_title: draft.paperTitle.trim() || undefined,
    paper_text: draft.paperText,
    review_text: draft.reviewText,
    submission_cutoff_date: draft.cutoffDate,
    dispute_type: draft.disputeType,
    ethics_config: {
      enable_bidirectional_neutrality: ethics.enable_bidirectional_neutrality,
      enable_fairness_rerank: ethics.enable_fairness_rerank,
      enable_privacy_sanitization: ethics.enable_privacy_sanitization,
      enable_prompt_injection_shield: ethics.enable_prompt_injection_shield,
      enable_strict_evidence_anchor: ethics.enable_strict_evidence_anchor,
      enable_human_review_gate: ethics.enable_human_review_gate,
    },
  };
}

export const MAX_PDF_BYTES = 50 * 1024 * 1024;
export async function validatePdf(file: File): Promise<void> {
  if (!/\.pdf$/i.test(file.name) || (file.type && !["application/pdf", "application/octet-stream"].includes(file.type))) throw new Error("请选择 PDF 文件（.pdf）。");
  if (!file.size) throw new Error("PDF 文件为空，请重新选择。");
  if (file.size > MAX_PDF_BYTES) throw new Error("PDF 不能超过 50 MB，请压缩 PDF，或提取正文后粘贴到下方正文框。");
  if (!(await file.slice(0, 5).text()).startsWith("%PDF-")) throw new Error("文件内容不是有效的 PDF，请重新选择。");
}
