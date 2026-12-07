import assert from "node:assert/strict";
import test from "node:test";
import { createApiClient } from "../src/lib/api";
import { caseToAuditRequest, demoCases, demoResults } from "../src/lib/mockData";

const noop = () => {};

test("case mapper excludes the AC reference field from inference input", () => {
  const request = caseToAuditRequest({ ...demoCases[0], ac_reference_note: "SECRET_REFERENCE" });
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
});

test("real POST stream reports progress and exactly one result", async () => {
  let delivered = 0;
  const api = createApiClient({ mode: "real", fetchImpl: async (url, init) => {
    assert.equal(String(url), "http://127.0.0.1:8000/api/v1/audit/stream");
    assert.equal(init?.method, "POST");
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
