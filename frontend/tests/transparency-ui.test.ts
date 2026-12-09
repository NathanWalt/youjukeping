import assert from "node:assert/strict";
import test from "node:test";
import { act, createElement } from "react";
import { JSDOM } from "jsdom";
import { caseSummary, demoCases, demoResults } from "../src/lib/mockData";
import type { HumanReviewRecord } from "../src/lib/contracts";

test("transparency follows the current audit and review, clears changed materials, and never requests benchmark reports", async () => {
  const dom = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost", pretendToBeVisual: true });
  for (const [name, value] of Object.entries({ window: dom.window, document: dom.window.document, navigator: dom.window.navigator,
    HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true,
    requestAnimationFrame: dom.window.requestAnimationFrame.bind(dom.window), cancelAnimationFrame: dom.window.cancelAnimationFrame.bind(dom.window) })) {
    Object.defineProperty(globalThis, name, { configurable: true, value });
  }
  Object.defineProperty(dom.window, "matchMedia", { value: () => ({ matches: true }) });
  dom.window.HTMLElement.prototype.scrollIntoView = function () {};
  const previousFetch = globalThis.fetch; const previousMode = process.env.NEXT_PUBLIC_USE_MOCK;
  process.env.NEXT_PUBLIC_USE_MOCK = "false";
  const requests: string[] = []; const reviews: HumanReviewRecord[] = [];
  const auditModes: string[] = [];
  let releaseAudit!: (response: Response) => void;
  const result = structuredClone(demoResults[0]); result.model_name = "test-model-real";
  globalThis.fetch = async (input, init) => {
    const path = new URL(String(input)).pathname; requests.push(path);
    assert.ok(!path.includes("/eval/"), "The current transparency page must not request archived benchmark data");
    if (path.endsWith("/health")) return Response.json({ status: "ok", engine_mode: "real", version: "test" });
    if (path.endsWith("/cases")) return Response.json(demoCases.map(caseSummary));
    if (path.includes("/cases/")) return Response.json({ ...demoCases[0], openreview_url: "https://openreview.net/forum?id=public-case" });
    if (path.endsWith("/audit/stream")) {
      auditModes.push((init!.headers as Record<string, string>)["X-Audit-Mode"] || "standard");
      return new Promise<Response>(resolve => { releaseAudit = resolve; });
    }
    if (path.endsWith("/history")) return Response.json(reviews);
    if (path.endsWith("/reviews/human-action")) {
      const payload = JSON.parse(init!.body as string);
      const record = { ...payload, record_id: "review-current", created_at: "2026-12-09T00:00:00Z" };
      reviews.push(record); return Response.json(record);
    }
    assert.fail("Unexpected request " + path);
  };
  const { createRoot } = await import("react-dom/client");
  const { default: Workbench } = await import("../src/components/Workbench");
  const container = dom.window.document.getElementById("root")!; const root = createRoot(container);
  async function waitFor(predicate: () => boolean) {
    for (let i = 0; i < 80; i++) { if (predicate()) return; await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)); }); }
    assert.fail("UI did not settle: " + container.textContent?.slice(-1800));
  }
  async function click(element: Element) { assert.ok(element); await act(async () => { element.dispatchEvent(new dom.window.MouseEvent("click", { bubbles: true })); }); }
  function button(text: string) { return [...container.querySelectorAll("button")].find(item => item.textContent?.trim() === text)!; }
  try {
    await act(async () => root.render(createElement(Workbench)));
    await waitFor(() => (container.querySelector("#paper-text") as HTMLTextAreaElement)?.value === demoCases[0].paper_excerpt);
    const beforeEntry = requests.length;
    await click(button("方法与透明度"));
    assert.equal(requests.length, beforeEntry);
    assert.ok(container.querySelector(".transparency-panel"));
    assert.equal(container.querySelector(".transparency-record"), null);
    assert.ok(container.querySelector('.transparency-source-link[href="https://openreview.net/forum?id=public-case"]'));
    assert.doesNotMatch(container.textContent!, /刷新评测摘要|Vanilla LLM|Full Agent/);
    await click(button("返回核查工作台"));
    const speed = container.querySelector<HTMLSelectElement>("#execution-mode")!;
    assert.equal(speed.value, "standard");
    await act(async () => { speed.value = "fast"; speed.dispatchEvent(new dom.window.Event("change", { bubbles: true })); });
    assert.match(container.querySelector(".execution-mode-field")!.textContent!, /关闭模型思考/);
    await click(button("开始快速核查"));
    assert.equal(speed.disabled, true);
    assert.deepEqual(auditModes, ["fast"]);
    await click(button("方法与透明度"));
    assert.match(container.querySelector(".transparency-empty")!.textContent!, /正在进行/);
    assert.equal(container.querySelector(".transparency-counts"), null);
    await act(async () => releaseAudit(new Response(`event: result\ndata: ${JSON.stringify(result)}\n\n`, { headers: { "Content-Type": "text/event-stream", "X-Audit-Mode": "fast" } })));
    await waitFor(() => !!container.querySelector(".transparency-record"));
    assert.match(container.querySelector(".transparency-record")!.textContent!, /test-model-real/);
    assert.match(container.querySelector(".transparency-record")!.textContent!, /快速核查 · 请求关闭思考/);
    assert.equal(container.querySelector(".transparency-counts strong")!.textContent, String(result.verdicts.length));
    await click(button("返回核查工作台"));
    await waitFor(() => !(container.querySelector(".human-review-gate fieldset") as HTMLFieldSetElement).disabled);
    const note = container.querySelector(".human-review-gate textarea")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(dom.window.HTMLTextAreaElement.prototype, "value")!.set!.call(note, "Checked the original sources and protocol");
      note.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    });
    await click(button("核验无误，采纳建议"));
    await waitFor(() => reviews.length === 1 && !button("方法与透明度").disabled);
    await click(button("方法与透明度"));
    assert.match(container.querySelector(".transparency-record")!.textContent!, /已人工采纳/);
    await click(button("返回核查工作台"));
    const completedSpeed = container.querySelector<HTMLSelectElement>("#execution-mode")!;
    await waitFor(() => !completedSpeed.disabled);
    await act(async () => { completedSpeed.value = "standard"; completedSpeed.dispatchEvent(new dom.window.Event("change", { bubbles: true })); });
    assert.equal(container.querySelector(".result-summary"), null);
    await click(button("方法与透明度"));
    assert.equal(container.querySelector(".transparency-record"), null);
    await click(button("返回核查工作台"));
    const title = container.querySelector("#paper-title")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype, "value")!.set!.call(title, "Edited materials");
      title.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    });
    await click(button("方法与透明度"));
    assert.equal(container.querySelector(".transparency-record"), null);
    assert.equal(container.querySelector(".transparency-counts"), null);
    assert.match(container.querySelector(".transparency-source")!.textContent!, /Edited materials/);
    await click(button("离线演示预览"));
    await waitFor(() => !!container.querySelector(".transparency-notice"));
    assert.match(container.querySelector(".transparency-notice")!.textContent!, /未执行真实模型/);
    assert.equal(container.querySelector(".transparency-record"), null);
    assert.equal(requests.filter(path => path.endsWith("/audit/stream")).length, 1);
    assert.equal(requests.filter(path => path.includes("/eval/")).length, 0);
  } finally {
    await act(async () => root.unmount()); dom.window.close(); globalThis.fetch = previousFetch;
    if (previousMode === undefined) delete process.env.NEXT_PUBLIC_USE_MOCK; else process.env.NEXT_PUBLIC_USE_MOCK = previousMode;
  }
});
