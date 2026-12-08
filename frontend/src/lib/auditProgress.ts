import type { AuditStage, SSEProgressEvent } from "./contracts";

export const auditStages: { stage: AuditStage; title: string }[] = [
  { stage: "parse_document", title: "解析材料" },
  { stage: "extract_claims", title: "提取主张与争议" },
  { stage: "retrieve_literature", title: "多源学术检索" },
  { stage: "compare_conditions", title: "时间锁与可比性核对" },
  { stage: "ethics_guardrails", title: "六维伦理护栏审查" },
  { stage: "synthesize_verdict", title: "生成有据评议" },
];
export type StageStatus = "pending" | "running" | "completed" | "warning" | "error" | "cancelled" | "not_reported";
export interface StageProgress {
  stage: AuditStage; title: string; status: StageStatus;
  detail: string; startedAt: number | null; finishedAt: number | null;
}
export function initialProgress(): StageProgress[] {
  return auditStages.map(item => ({ ...item, status: "pending", detail: "", startedAt: null, finishedAt: null }));
}

export function recordProgress(current: StageProgress[], event: SSEProgressEvent, receivedAt: number): StageProgress[] {
  const index = auditStages.findIndex(item => item.stage === event.stage);
  if (index < 0) return current;
  return current.map((item, position) => {
    if (position < index && item.startedAt !== null && item.finishedAt === null) {
      return { ...item, status: item.status === "warning" ? "warning" : "completed", finishedAt: Math.max(item.startedAt, receivedAt) };
    }
    if (position !== index) return item;
    // Late duplicate "running" messages must not reopen a finished stage.
    if (item.finishedAt !== null && event.status === "running") return item;
    const status = item.status === "error" ? "error" : item.status === "warning" && event.status === "completed" ? "warning" : event.status;
    const terminal = event.status === "completed" || event.status === "error";
    return { ...item, status,
      detail: item.status === "warning" && event.status === "completed" ? item.detail : event.detail,
      startedAt: item.startedAt ?? receivedAt,
      finishedAt: terminal ? item.finishedAt ?? Math.max(item.startedAt ?? receivedAt, receivedAt) : item.finishedAt,
    };
  });
}

export function closeProgress(current: StageProgress[], reason: "result" | "error" | "cancelled", now: number): StageProgress[] {
  return current.map(item => {
    if (item.startedAt !== null && item.finishedAt === null) return { ...item,
      status: reason === "result" ? item.status === "warning" ? "warning" : "completed" : reason,
      finishedAt: Math.max(item.startedAt, now),
    };
    // A result is not proof that every stage ran. Preserve missing reports explicitly.
    if (reason === "result" && item.status === "pending") return { ...item, status: "not_reported" };
    return item;
  });
}

export function formatElapsed(ms: number): string { return `${(Math.max(0, ms) / 1000).toFixed(1)} 秒`; }
