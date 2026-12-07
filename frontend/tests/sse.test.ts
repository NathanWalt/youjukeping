import assert from "node:assert/strict";
import test from "node:test";
import { consumeAuditStream } from "../src/lib/sse";
import { demoResults } from "../src/lib/mockData";

const progress = { step_index: 1, total_steps: 6, stage: "parse_document", title: "解析中文材料", detail: "开始", status: "running", timestamp: "2026-12-08T00:00:00Z" };
function response(text: string, bytewise = false) {
  const bytes = new TextEncoder().encode(text);
  return new Response(new ReadableStream({ start(controller) {
    if (bytewise) for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
    else controller.enqueue(bytes);
    controller.close();
  } }), { headers: { "Content-Type": "text/event-stream; charset=utf-8" } });
}
const noop = () => {};

test("SSE reassembles UTF-8 and CRLF frames split at every byte", async () => {
  const seen: string[] = [];
  const final = structuredClone(demoResults[0]);
  const text = `: heartbeat\r\nevent: progress\r\ndata: ${JSON.stringify(progress)}\r\n\r\nevent: result\r\ndata: ${JSON.stringify(final)}\r\n\r\n`;
  const result = await consumeAuditStream(response(text, true), { onProgress: value => seen.push(value.title), onResult: value => seen.push(value.audit_id) });
  assert.deepEqual(seen, ["解析中文材料", final.audit_id]);
  assert.equal(result.audit_id, final.audit_id);
});

test("SSE handles multiline data, ignores other events and flushes final frame at EOF", async () => {
  const result = await consumeAuditStream(response(`event: metadata\ndata: not JSON\n\nevent: result\ndata: {\ndata: ${JSON.stringify(demoResults[1]).slice(1)}`), { onProgress: noop, onResult: noop });
  assert.equal(result.case_id, demoResults[1].case_id);
});

test("SSE reports server error frames", async () => {
  await assert.rejects(consumeAuditStream(response('event: error\ndata: {"message":"检索失败"}\n\n'), { onProgress: noop, onResult: noop }), /检索失败/);
});

test("SSE rejects malformed JSON and incomplete streams", async () => {
  await assert.rejects(consumeAuditStream(response('event: progress\ndata: {broken}\n\n'), { onProgress: noop, onResult: noop }), /JSON/);
  await assert.rejects(consumeAuditStream(response(`event: progress\ndata: ${JSON.stringify(progress)}\n\n`), { onProgress: noop, onResult: noop }), /尚未收到最终结果/);
});

test("SSE rejects invalid progress and wrong response content type", async () => {
  await assert.rejects(consumeAuditStream(response('event: progress\ndata: {"step_index":99}\n\n'), { onProgress: noop, onResult: noop }), /共享契约/);
  await assert.rejects(consumeAuditStream(new Response('{}'), { onProgress: noop, onResult: noop }), /SSE/);
});

test("SSE cancellation releases a pending read without delivering a result", async () => {
  let cancelled = false;
  const controller = new AbortController();
  const stream = new ReadableStream({ cancel() { cancelled = true; } });
  const pending = consumeAuditStream(new Response(stream, { headers: { "Content-Type": "text/event-stream" } }), { onProgress: noop, onResult: () => assert.fail("cancelled stream delivered a result") }, controller.signal);
  controller.abort();
  await assert.rejects(pending, { name: "AbortError" });
  assert.equal(cancelled, true);
});
