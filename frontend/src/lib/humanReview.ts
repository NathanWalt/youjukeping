import type { AuditResult, HumanReviewActionRequest, HumanReviewRecord } from "./contracts";
import { safeSourceUrl } from "./evidence";

export const reviewActions = {
  approve: "核验无误，采纳建议",
  reject_with_correction: "标记系统误判并提交纠错说明",
  supplement_evidence: "补充额外公开文献证据链接",
};
export const reviewStatusLabels = {
  pending: "待人工复核确认", approved: "已人工采纳",
  rejected_with_correction: "已提交纠错 · 待复核", supplemented: "已补充证据 · 待核验",
};
export function actionStatus(action: HumanReviewRecord["action"]): AuditResult["human_review_status"] {
  return { approve: "approved", reject_with_correction: "rejected_with_correction", supplement_evidence: "supplemented" }[action] as AuditResult["human_review_status"];
}
export function validateReviewRequest(payload: HumanReviewActionRequest): void {
  if (!payload.audit_id?.trim() || !Object.hasOwn(reviewActions, payload.action)) throw new Error("缺少有效的核查标识或复核操作。");
  if (typeof payload.reviewer_note !== "string" || !payload.reviewer_note.trim()) throw new Error("请填写核验依据或纠错说明。");
  if (payload.action === "supplement_evidence" && !safeSourceUrl(payload.supplemental_evidence_url)) throw new Error("请填写有效的公开 HTTP(S) 文献链接，不含账户凭据。");
}
export function validateReviewHistory(records: HumanReviewRecord[], auditId: string): void {
  if (!Array.isArray(records) || records.some(record => !record || record.audit_id !== auditId ||
      typeof record.record_id !== "string" || !record.record_id.trim() ||
      !Object.hasOwn(reviewActions, record.action) || typeof record.reviewer_note !== "string" ||
      (record.claim_id != null && typeof record.claim_id !== "string") ||
      (record.supplemental_evidence_url != null && typeof record.supplemental_evidence_url !== "string") ||
      typeof record.created_at !== "string" || Number.isNaN(Date.parse(record.created_at)))) {
    throw new Error("后端没有返回有效且匹配的复核记录。");
  }
}
export function validateReviewReceipt(record: HumanReviewRecord, payload: HumanReviewActionRequest): void {
  validateReviewHistory([record], payload.audit_id);
  if ((record.claim_id ?? null) !== (payload.claim_id ?? null) || record.action !== payload.action ||
      record.reviewer_note !== payload.reviewer_note || (record.supplemental_evidence_url ?? null) !== (payload.supplemental_evidence_url ?? null)) {
    throw new Error("复核回执与本次操作不匹配，尚未确认保存。");
  }
}
export function orderedReviews(records: HumanReviewRecord[]): HumanReviewRecord[] {
  return [...new Map(records.map(record => [record.record_id, record])).values()].sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at));
}
export function claimReviewStatus(records: HumanReviewRecord[], claimId: string): AuditResult["human_review_status"] {
  const record = orderedReviews(records).filter(item => !item.claim_id || item.claim_id === claimId).at(-1);
  return record ? actionStatus(record.action) : "pending";
}
