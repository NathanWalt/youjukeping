import type { AuditResult, SSEProgressEvent } from "./contracts";

export class AuditStreamError extends Error {
  constructor(message: string) { super(message); this.name = "AuditStreamError"; }
}

export interface StreamCallbacks {
  onProgress: (event: SSEProgressEvent) => void;
  onResult: (result: AuditResult) => void;
}

// Read lines rather than network chunks: a frame (or a UTF-8 character) can span reads.
export async function consumeAuditStream(
  response: Response,
  callbacks: StreamCallbacks,
  signal?: AbortSignal,
  onChunkActivity?: () => void,
): Promise<AuditResult> {
  if (!response.body) throw new AuditStreamError("核查响应没有可读取的数据流。");
  if (!response.headers.get("content-type")?.includes("text/event-stream")) {
    throw new AuditStreamError("服务器未返回约定的 SSE 核查流。");
  }
  signal?.throwIfAborted();
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  let eventName = "message";
  let data: string[] = [];
  let result: AuditResult | undefined;
  const cancel = () => { void reader.cancel().catch(() => undefined); };
  signal?.addEventListener("abort", cancel, { once: true });

  function dispatch() {
    if (data.length === 0) { eventName = "message"; return; }
    const kind = eventName;
    const raw = data.join("\n");
    data = []; eventName = "message";
    if (!["progress", "result", "error"].includes(kind)) return;
    let value: unknown;
    try { value = JSON.parse(raw); }
    catch { throw new AuditStreamError("核查流包含无法解析的 JSON 数据。"); }
    if (typeof value !== "object" || value === null) throw new AuditStreamError("核查流事件格式不正确。");
    if (kind === "error") {
      throw new AuditStreamError("message" in value && typeof value.message === "string" ? value.message : "服务器执行核查失败。");
    }
    if (kind === "progress") {
      const p = value as SSEProgressEvent;
      const stages = ["parse_document", "extract_claims", "retrieve_literature", "compare_conditions", "ethics_guardrails", "synthesize_verdict"];
      if (!Number.isInteger(p.step_index) || p.step_index < 1 || p.step_index > 6 || p.total_steps !== 6 ||
          !stages.includes(p.stage) || !["running", "completed", "warning", "error"].includes(p.status) ||
          typeof p.title !== "string" || typeof p.detail !== "string" || typeof p.timestamp !== "string") {
        throw new AuditStreamError("核查进度不符合共享契约。");
      }
      callbacks.onProgress(p);
    } else {
      const r = value as AuditResult;
      if (typeof r.audit_id !== "string" || typeof r.session_id !== "string" ||
          !Array.isArray(r.verdicts) || !Array.isArray(r.evidence_anchors) || !r.ethics_report ||
          !["completed", "blocked_by_ethics", "abstained"].includes(r.status)) {
        throw new AuditStreamError("核查结果不符合共享契约。");
      }
      result = r;
      callbacks.onResult(r);
    }
  }

  function consumeLine(line: string) {
    if (line === "") { dispatch(); return; }
    if (line.startsWith(":")) return;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") eventName = value;
    if (field === "data") data.push(value);
  }

  function drain(final = false) {
    let pos: number;
    while ((pos = pending.search(/[\r\n]/)) >= 0) {
      if (pending[pos] === "\r" && pos === pending.length - 1 && !final) break;
      const width = pending[pos] === "\r" && pending[pos + 1] === "\n" ? 2 : 1;
      const line = pending.slice(0, pos);
      pending = pending.slice(pos + width);
      consumeLine(line);
      if (result) return;
    }
  }

  try {
    while (!result) {
      signal?.throwIfAborted();
      const { value, done } = await reader.read();
      signal?.throwIfAborted();
      if (!done && value && value.byteLength > 0) onChunkActivity?.();
      pending += done ? decoder.decode() : decoder.decode(value, { stream: true });
      drain(done);
      if (done) {
        if (!result && pending) consumeLine(pending);
        if (!result) dispatch();
        break;
      }
    }
    if (!result) throw new AuditStreamError("核查连接提前结束，尚未收到最终结果，请重试。");
    return result;
  } finally {
    signal?.removeEventListener("abort", cancel);
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
