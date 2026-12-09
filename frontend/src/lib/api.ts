import type {
  AuditRequest, AuditResult, BenchmarkSummary, HumanReviewActionRequest, HumanReviewRecord, PresetCaseDetail, PresetCaseSummary, SessionPurgeResponse, SSEProgressEvent,
} from "./contracts";
import { caseSummary, createDemoResult, demoBenchmark, demoCases } from "./mockData";
import { validatePdf } from "./auditInput";
import { validateReviewHistory, validateReviewReceipt, validateReviewRequest } from "./humanReview";
import { validateBenchmarkSummary } from "./benchmark";
import { consumeAuditStream } from "./sse";

export type ApiMode = "real" | "mock";
export type AuditExecutionMode = "standard" | "fast";
export interface HealthResponse { status: string; engine_mode: "real" | "fallback_stub"; version: string }
// HealthResponse is defined in openapi_routes.md rather than types.ts.
export interface UploadResponse {
  session_id: string; paper_title: string; page_count: number;
  extracted_text: string; metadata_stripped: boolean;
}
interface ClientOptions {
  mode?: ApiMode; baseUrl?: string; fetchImpl?: typeof fetch;
  requestTimeoutMs?: number; streamTimeoutMs?: number; uploadTimeoutMs?: number; mockStepDelayMs?: number;
}

export class ApiError extends Error {
  constructor(message: string, public readonly status?: number) { super(message); this.name = "ApiError"; }
}

export const configuredMode: ApiMode = process.env.NEXT_PUBLIC_USE_MOCK === "true" ? "mock" : "real";
export const configuredBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000/api/v1";

function wait(ms: number, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    signal?.throwIfAborted();
    const onAbort = () => { clearTimeout(timer); reject(signal?.reason); };
    const timer = setTimeout(() => { signal?.removeEventListener("abort", onAbort); resolve(); }, ms);
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

export function createApiClient(options: ClientOptions = {}) {
  const mode = options.mode ?? configuredMode;
  const baseUrl = (options.baseUrl ?? configuredBaseUrl).replace(/\/+$/, "");
  const transport = options.fetchImpl ?? fetch;
  const demoSessions = new Set<string>();
  const audits = new Map<string, AuditResult>();
  const reviews = new Map<string, HumanReviewRecord[]>();
  const purgedDemoSessions = new Set<string>();

  async function request<T>(path: string, init: RequestInit = {}, signal?: AbortSignal, timeoutMs = options.requestTimeoutMs ?? 6000): Promise<T> {
    const timeout = AbortSignal.timeout(timeoutMs);
    const activeSignal = signal ? AbortSignal.any([signal, timeout]) : timeout;
    let response: Response;
    try { response = await transport(baseUrl + path, { ...init, credentials: "include", signal: activeSignal }); }
    catch (error) {
      signal?.throwIfAborted();
      if (timeout.aborted) throw new ApiError("后端请求超时，请检查服务后重试。");
      throw new ApiError(error instanceof Error ? `无法连接后端：${error.message}` : "无法连接后端。");
    }
    if (!response.ok) throw new ApiError(`后端请求失败（HTTP ${response.status}）。`, response.status);
    return await response.json() as T;
  }

  function findCase(caseId: string) {
    const detail = demoCases.find(item => item.case_id === caseId);
    if (!detail) throw new ApiError("未找到该离线演示案例。", 404);
    return structuredClone(detail);
  }

  return {
    mode, baseUrl,
    async fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
      if (mode === "mock") return { status: "ok", engine_mode: "fallback_stub", version: "0.1.0-demo" };
      return request("/health", {}, signal);
    },
    async fetchPresetCases(signal?: AbortSignal): Promise<PresetCaseSummary[]> {
      if (mode === "mock") return demoCases.map(caseSummary);
      return request("/cases", {}, signal);
    },
    async fetchCaseDetail(caseId: string, signal?: AbortSignal): Promise<PresetCaseDetail> {
      if (mode === "mock") return findCase(caseId);
      return request(`/cases/${encodeURIComponent(caseId)}`, {}, signal);
    },
    async uploadSessionPdf(file: File, reviewText = "", signal?: AbortSignal): Promise<UploadResponse> {
      signal?.throwIfAborted();
      if (mode === "mock") throw new ApiError("离线演示不上传或解析 PDF，请粘贴正文或连接真实后端。");
      await validatePdf(file);
      signal?.throwIfAborted();
      const body = new FormData(); body.append("file", file); body.append("review_text", reviewText);
      const result = await request<UploadResponse>("/sessions/upload", { method: "POST", body }, signal, options.uploadTimeoutMs ?? 60000);
      if (!result || typeof result.session_id !== "string" || !result.session_id.trim() ||
          typeof result.paper_title !== "string" || typeof result.extracted_text !== "string" || !result.extracted_text.trim() ||
          !Number.isInteger(result.page_count) || result.page_count < 1 || typeof result.metadata_stripped !== "boolean") {
        throw new ApiError("后端没有返回有效的 PDF 解析结果，请检查文件后重试。");
      }
      return result;
    },
    async purgeSession(sessionId: string, signal?: AbortSignal): Promise<SessionPurgeResponse> {
      signal?.throwIfAborted();
      if (!sessionId.trim()) throw new ApiError("缺少可清理的会话标识。");
      if (mode === "mock") {
        if (!demoSessions.has(sessionId) && !purgedDemoSessions.has(sessionId)) throw new ApiError("未找到该本地演示会话。", 404);
        demoSessions.delete(sessionId); purgedDemoSessions.add(sessionId);
        for (const [auditId, audit] of audits) {
          if (audit.session_id === sessionId) { audits.delete(auditId); reviews.delete(auditId); }
        }
        return { session_id: sessionId, purged_files_count: 0, purged_at: new Date().toISOString(), message: "已清除本页演示会话；没有上传或物理删除真实文件。" };
      }
      const result = await request<SessionPurgeResponse>(`/sessions/${encodeURIComponent(sessionId)}/purge`, { method: "DELETE" }, signal);
      if (!result || result.session_id !== sessionId || !Number.isSafeInteger(result.purged_files_count) || result.purged_files_count < 0 ||
          typeof result.purged_at !== "string" || Number.isNaN(Date.parse(result.purged_at)) || typeof result.message !== "string") {
        throw new ApiError("后端没有返回有效且匹配的清理回执，本页材料保留，请核验后重试。");
      }
      return result;
    },
    async submitHumanReview(payload: HumanReviewActionRequest, signal?: AbortSignal): Promise<HumanReviewRecord> {
      signal?.throwIfAborted();
      validateReviewRequest(payload);
      if (mode === "mock") {
        const audit = audits.get(payload.audit_id);
        if (!audit) throw new ApiError("未找到该演示核查记录。", 404);
        if (payload.claim_id && !audit.verdicts.some(item => item.claim_id === payload.claim_id)) throw new ApiError("未找到该争议。", 404);
        const record: HumanReviewRecord = { ...payload, record_id: `demo-review-${crypto.randomUUID()}`, created_at: new Date().toISOString() };
        reviews.set(payload.audit_id, [...(reviews.get(payload.audit_id) ?? []), record]);
        return structuredClone(record);
      }
      const record = await request<HumanReviewRecord>("/reviews/human-action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }, signal);
      validateReviewReceipt(record, payload);
      return record;
    },
    async fetchReviewHistory(auditId: string, signal?: AbortSignal): Promise<HumanReviewRecord[]> {
      signal?.throwIfAborted();
      if (mode === "mock") {
        if (!audits.has(auditId)) throw new ApiError("未找到该演示核查记录。", 404);
        return structuredClone(reviews.get(auditId) ?? []);
      }
      const history = await request<HumanReviewRecord[]>(`/reviews/${encodeURIComponent(auditId)}/history`, {}, signal);
      validateReviewHistory(history, auditId);
      return history;
    },
    async fetchBenchmarkSummary(signal?: AbortSignal): Promise<BenchmarkSummary> {
      signal?.throwIfAborted();
      const summary: unknown = mode === "mock" ? structuredClone(demoBenchmark) : await request("/eval/summary", { cache: "no-store" }, signal);
      signal?.throwIfAborted();
      validateBenchmarkSummary(summary);
      return summary;
    },
    async streamAudit(
      payload: AuditRequest,
      onProgress: (event: SSEProgressEvent) => void,
      onResult: (result: AuditResult) => void,
      onError: (error: Error) => void,
      signal?: AbortSignal,
      executionMode: AuditExecutionMode = "standard",
    ): Promise<void> {
      try {
        signal?.throwIfAborted();
        if (mode === "mock") {
          if (payload.case_id) findCase(payload.case_id);
          const result = createDemoResult(payload);
          const stages: SSEProgressEvent["stage"][] = ["parse_document", "extract_claims", "retrieve_literature", "compare_conditions", "ethics_guardrails", "synthesize_verdict"];
          const titles = ["解析材料", "提取主张与争议", "多源学术检索", "时间锁与可比性核对", "六维伦理护栏审查", "生成有据评议"];
          for (let index = 0; index < stages.length; index++) {
            const event: SSEProgressEvent = { step_index: index + 1, total_steps: 6, stage: stages[index], title: titles[index], detail: "离线样例回放，未调用检索或模型服务。", status: "running", timestamp: new Date().toISOString() };
            onProgress(event);
            await wait(options.mockStepDelayMs ?? 450, signal);
            signal?.throwIfAborted();
            onProgress({ ...event, status: "completed", timestamp: new Date().toISOString() });
          }
          signal?.throwIfAborted();
          result.audit_id = `demo-audit-${crypto.randomUUID()}`;
          result.session_id = `demo-session-${crypto.randomUUID()}`;
          result.created_at = new Date().toISOString();
          demoSessions.add(result.session_id);
          audits.set(result.audit_id, structuredClone(result));
          onResult(structuredClone(result));
          return;
        }
        const idleTimeoutMs = options.streamTimeoutMs ?? 120000;
        const idleController = new AbortController();
        let idleTimer: ReturnType<typeof setTimeout> | undefined;
        const resetIdleTimer = () => {
          if (idleTimer !== undefined) clearTimeout(idleTimer);
          idleTimer = setTimeout(() => {
            idleController.abort(new DOMException("核查流长时间无响应，连接已超时。", "TimeoutError"));
          }, idleTimeoutMs);
        };
        resetIdleTimer();
        const activeSignal = signal ? AbortSignal.any([signal, idleController.signal]) : idleController.signal;
        try {
          const response = await transport(baseUrl + "/audit/stream", {
            method: "POST", credentials: "include", headers: { "Content-Type": "application/json", Accept: "text/event-stream", ...(executionMode === "fast" ? { "X-Audit-Mode": "fast" } : {}) },
            body: JSON.stringify(payload), signal: activeSignal,
          });
          if (!response.ok) throw new ApiError(`核查请求失败（HTTP ${response.status}）。`, response.status);
          if (executionMode === "fast" && response.headers.get("X-Audit-Mode") !== "fast") {
            await response.body?.cancel();
            throw new ApiError("后端未确认快速核查模式，请更新并重启后端后重试。");
          }
          resetIdleTimer();
          await consumeAuditStream(response, { onProgress, onResult }, activeSignal, resetIdleTimer);
        } finally {
          if (idleTimer !== undefined) clearTimeout(idleTimer);
        }
      } catch (error) {
        if (signal?.aborted) return; // User cancellation is not a service failure.
        onError(error instanceof Error ? error : new ApiError("核查执行失败。"));
      }
    },
  };
}
