import assert from "node:assert/strict";
import test from "node:test";
import { createApiClient } from "../src/lib/api";
import { demoCases, demoResults } from "../src/lib/mockData";
import { buildAuditRequest, draftFromCase } from "../src/lib/auditInput";

const noop = () => {};

test("case mapper excludes the AC reference field from inference input", () => {
  const request = buildAuditRequest(draftFromCase({ ...demoCases[0], ac_reference_note: "SECRET_REFERENCE" }));
  assert.equal("ac_reference_note" in request, false);
  assert.equal(JSON.stringify(request).includes("SECRET_REFERENCE"), false);
  assert.equal(request.paper_text, demoCases[0].paper_excerpt);
});

test("real client follows GET routes and encodes case IDs", async () => {
  const calls: { url: string; init: RequestInit }[] = [];
  const api = createApiClient({ mode: "real", baseUrl: "http://backend/api/v1/", fetchImpl: async (input, init = {}) => {
    calls.push({ url: String(input), init });
    return Response.json({ status: "ok" });
  } });
  await api.fetchHealth(); await api.fetchPresetCases(); await api.fetchCaseDetail("a/b");
  assert.deepEqual(calls.map(call => call.url), ["http://backend/api/v1/health", "http://backend/api/v1/cases", "http://backend/api/v1/cases/a%2Fb"]);
  assert.ok(calls.every(call => !call.init.method || call.init.method === "GET"));
  assert.ok(calls.every(call => call.init.credentials === "include"));
});

test("real POST stream reports progress and exactly one result", async () => {
  let delivered = 0;
  const api = createApiClient({ mode: "real", fetchImpl: async (url, init) => {
    assert.equal(String(url), "http://127.0.0.1:8000/api/v1/audit/stream");
    assert.equal(init?.method, "POST");
    assert.equal(init?.credentials, "include");
    assert.equal((init?.headers as Record<string, string>).Accept, "text/event-stream");
    return new Response(`event: result\ndata: ${JSON.stringify(demoResults[0])}\n\n`, { headers: { "Content-Type": "text/event-stream" } });
  } });
  await api.streamAudit({}, noop, () => delivered++, error => assert.fail(error.message));
  assert.equal(delivered, 1);
});

test("real errors never silently return mock data", async () => {
  const api = createApiClient({ mode: "real", fetchImpl: async () => { throw new TypeError("Failed to fetch"); } });
  await assert.rejects(api.fetchPresetCases(), /无法连接后端/);
  let errorCount = 0;
  await api.streamAudit({}, noop, () => assert.fail("unexpected mock result"), () => errorCount++);
  assert.equal(errorCount, 1); assert.equal(api.mode, "real");
});

test("HTTP errors are surfaced in JSON and streaming requests", async () => {
  const api = createApiClient({ mode: "real", fetchImpl: async () => new Response("unavailable", { status: 503 }) });
  await assert.rejects(api.fetchHealth(), /503/);
  let message = "";
  await api.streamAudit({}, noop, () => assert.fail("unexpected result"), error => { message = error.message; });
  assert.match(message, /503/);
});

test("request timeout is distinguished from caller cancellation", async () => {
  const transport: typeof fetch = async (_input, init) => new Promise((_resolve, reject) => {
    init?.signal?.addEventListener("abort", () => reject(init.signal?.reason), { once: true });
  });
  // Keep the event loop alive: AbortSignal.timeout uses an unref'ed timer in Node.
  const keepAlive = setTimeout(noop, 1000);
  try {
    const api = createApiClient({ mode: "real", fetchImpl: transport, requestTimeoutMs: 5 });
    await assert.rejects(api.fetchHealth(), /超时/);
    const controller = new AbortController();
    const pending = api.fetchPresetCases(controller.signal); controller.abort();
    await assert.rejects(pending, { name: "AbortError" });
  } finally { clearTimeout(keepAlive); }
});

test("SSE heartbeat comments extend stream idle deadline while stalled streams time out", async () => {
  const encoder = new TextEncoder();
  let delivered = 0;
  const activeApi = createApiClient({
    mode: "real",
    streamTimeoutMs: 25,
    fetchImpl: async () => {
      const stream = new ReadableStream<Uint8Array>({
        async start(ctrl) {
          for (let i = 0; i < 4; i++) {
            await new Promise(r => setTimeout(r, 12));
            ctrl.enqueue(encoder.encode(": keepalive\n\n"));
          }
          ctrl.enqueue(encoder.encode(`event: result\ndata: ${JSON.stringify(demoResults[0])}\n\n`));
          ctrl.close();
        },
      });
      return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
    },
  });
  await activeApi.streamAudit({}, noop, () => delivered++, err => assert.fail(err.message));
  assert.equal(delivered, 1);

  let timedOutName = "";
  const stalledApi = createApiClient({
    mode: "real",
    streamTimeoutMs: 15,
    fetchImpl: async (_url, init) => {
      const stream = new ReadableStream<Uint8Array>({
        start(ctrl) {
          init?.signal?.addEventListener("abort", () => {
            try { ctrl.error(init.signal?.reason); } catch { /* stream closed */ }
          }, { once: true });
        },
      });
      return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
    },
  });
  await stalledApi.streamAudit({}, noop, () => assert.fail("unexpected result"), err => { timedOutName = err.name; });
  assert.equal(timedOutName, "TimeoutError");
});

test("offline client replays six stages without network or fixture mutation", async () => {
  const api = createApiClient({ mode: "mock", mockStepDelayMs: 0, fetchImpl: async () => { throw new Error("mock accessed network"); } });
  const complete: string[] = [];
  const original = structuredClone(demoResults[1]);
  let result = demoResults[0];
  await api.streamAudit({ case_id: demoCases[1].case_id }, event => { if (event.status === "completed") complete.push(event.stage); }, value => { result = value; }, error => assert.fail(error.message));
  assert.equal(complete.length, 6); assert.equal(result.case_id, demoCases[1].case_id);
  assert.match(result.model_name, /no-model/);
  assert.notEqual(result.audit_id, original.audit_id);
  assert.deepEqual(demoResults[1], original);
});

test("offline cancellation does not deliver results or report a service error", async () => {
  const api = createApiClient({ mode: "mock", mockStepDelayMs: 5 });
  const controller = new AbortController();
  await api.streamAudit({ case_id: demoCases[0].case_id }, () => controller.abort(), () => assert.fail("cancelled flow returned a result"), error => assert.fail(error.message), controller.signal);
});

test("offline mode rejects unknown cases", async () => {
  const api = createApiClient({ mode: "mock" });
  await assert.rejects(api.fetchCaseDetail("not-a-case"), /未找到/);
});

const pdf = () => new File(["%PDF-1.7\nfixture"], "paper.pdf", { type: "application/pdf" });
const uploaded = { session_id: "session-2", paper_title: "Uploaded paper", page_count: 2, extracted_text: "Paper body from backend", metadata_stripped: true };

test("PDF upload sends multipart file and review without overriding the boundary", async () => {
  const api = createApiClient({ mode: "real", fetchImpl: async (url, init) => {
    assert.equal(String(url), "http://127.0.0.1:8000/api/v1/sessions/upload");
    assert.equal(init?.method, "POST"); assert.equal(init?.headers, undefined);
    const body = init?.body as FormData;
    assert.equal((body.get("file") as File).name, "paper.pdf");
    assert.equal(body.get("review_text"), "Review with citation request");
    return Response.json(uploaded);
  } });
  assert.deepEqual(await api.uploadSessionPdf(pdf(), "Review with citation request"), uploaded);
});

test("upload preserves false privacy confirmation and rejects malformed responses", async () => {
  const api = createApiClient({ mode: "real", fetchImpl: async () => Response.json({ ...uploaded, metadata_stripped: false }) });
  assert.equal((await api.uploadSessionPdf(pdf())).metadata_stripped, false);
  for (const response of [{ ...uploaded, metadata_stripped: "true" }, { ...uploaded, session_id: "" }, { ...uploaded, extracted_text: "" }, { ...uploaded, page_count: 0 }]) {
    const broken = createApiClient({ mode: "real", fetchImpl: async () => Response.json(response) });
    await assert.rejects(broken.uploadSessionPdf(pdf()), /有效的 PDF 解析结果/);
  }
});

test("invalid PDFs and offline uploads never reach the network", async () => {
  const noNetwork = async () => { assert.fail("invalid or offline upload reached network"); };
  const api = createApiClient({ mode: "real", fetchImpl: noNetwork });
  await assert.rejects(api.uploadSessionPdf(new File(["not a PDF"], "paper.pdf")), /不是有效的 PDF/);
  await assert.rejects(createApiClient({ mode: "mock", fetchImpl: noNetwork }).uploadSessionPdf(pdf()), /离线演示不上传/);
});

test("upload cancellation is propagated to the fetch transport", async () => {
  const controller = new AbortController();
  const api = createApiClient({ mode: "real", fetchImpl: async (_url, init) => {
    controller.abort();
    init?.signal?.throwIfAborted();
    assert.fail("aborted upload completed");
  } });
  await assert.rejects(api.uploadSessionPdf(pdf(), "", controller.signal), { name: "AbortError" });
});

const purgeReceipt = { session_id: "s/1", purged_files_count: 2, purged_at: "2026-12-08T00:00:00Z", message: "Temporary files purged" };

test("real purge uses encoded DELETE route and requires matching confirmation", async () => {
  const api = createApiClient({ mode: "real", fetchImpl: async (url, init) => {
    assert.equal(String(url), "http://127.0.0.1:8000/api/v1/sessions/s%2F1/purge");
    assert.equal(init?.method, "DELETE"); return Response.json(purgeReceipt);
  } });
  assert.deepEqual(await api.purgeSession("s/1"), purgeReceipt);
  for (const response of [{ ...purgeReceipt, session_id: "other-session" }, { ...purgeReceipt, purged_files_count: -1 }, { ...purgeReceipt, purged_at: "invalid-date" }]) {
    const broken = createApiClient({ mode: "real", fetchImpl: async () => Response.json(response) });
    await assert.rejects(broken.purgeSession("s/1"), /清理回执/);
  }
});

test("purge failures do not silently fall back and caller cancellation propagates", async () => {
  const api = createApiClient({ mode: "real", fetchImpl: async () => new Response("unavailable", { status: 503 }) });
  await assert.rejects(api.purgeSession("s/1"), /503/);
  const controller = new AbortController(); controller.abort();
  await assert.rejects(api.purgeSession("s/1", controller.signal), { name: "AbortError" });
});

test("demo cleanup is local, scoped to known sessions and safely repeatable", async () => {
  const api = createApiClient({ mode: "mock", mockStepDelayMs: 0, fetchImpl: async () => assert.fail("demo cleanup accessed network") });
  let sessionId = "";
  await api.streamAudit({ case_id: demoCases[0].case_id }, noop, result => { sessionId = result.session_id; }, error => assert.fail(error.message));
  const receipt = await api.purgeSession(sessionId);
  assert.equal(receipt.purged_files_count, 0); assert.match(receipt.message, /没有上传或物理删除真实文件/);
  assert.equal((await api.purgeSession(sessionId)).purged_files_count, 0);
  await assert.rejects(api.purgeSession("unknown"), /未找到/);
  await assert.rejects(createApiClient({ mode: "mock" }).purgeSession(sessionId), /未找到/);
});

test("fast audits require a confirmed request-scoped mode without altering the shared payload", async () => {
  const payload = buildAuditRequest(draftFromCase(demoCases[0]));
  const before = structuredClone(payload);
  let delivered = 0;
  const api = createApiClient({ mode: "real", fetchImpl: async (_url, init) => {
    assert.equal((init!.headers as Record<string, string>)["X-Audit-Mode"], "fast");
    assert.deepEqual(JSON.parse(init!.body as string), before);
    return new Response(`event: result\ndata: ${JSON.stringify(demoResults[0])}\n\n`, { headers: { "Content-Type": "text/event-stream", "X-Audit-Mode": "fast" } });
  } });
  await api.streamAudit(payload, noop, () => delivered++, error => assert.fail(error.message), undefined, "fast");
  assert.equal(delivered, 1);
  assert.deepEqual(payload, before);
  for (const replyMode of [null, "standard"]) {
    let message = "";
    const headers: Record<string, string> = { "Content-Type": "text/event-stream" };
    if (replyMode) headers["X-Audit-Mode"] = replyMode;
    const unconfirmed = createApiClient({ mode: "real", fetchImpl: async () => new Response("", { headers }) });
    await unconfirmed.streamAudit(payload, noop, () => assert.fail("Unconfirmed fast mode must not deliver a result"), error => { message = error.message; }, undefined, "fast");
    assert.match(message, /后端未确认快速核查模式/);
  }
});

test("standard audits do not force a thinking override and fast demo mode uses no network", async () => {
  const api = createApiClient({ mode: "real", fetchImpl: async (_url, init) => {
    assert.equal((init!.headers as Record<string, string>)["X-Audit-Mode"], undefined);
    return new Response(`event: result\ndata: ${JSON.stringify(demoResults[0])}\n\n`, { headers: { "Content-Type": "text/event-stream" } });
  } });
  await api.streamAudit({}, noop, noop, error => assert.fail(error.message));
  const demo = createApiClient({ mode: "mock", mockStepDelayMs: 0, fetchImpl: async () => assert.fail("Demo mode must not call a model") });
  let delivered = 0;
  await demo.streamAudit({ case_id: demoCases[0].case_id }, noop, () => delivered++, error => assert.fail(error.message), undefined, "fast");
  assert.equal(delivered, 1);
});
