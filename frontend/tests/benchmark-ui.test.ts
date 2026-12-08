import assert from "node:assert/strict";
import test from "node:test";
import { act, createElement } from "react";
import { JSDOM } from "jsdom";
import { demoBenchmark } from "../src/lib/mockData";

test("workbench loads benchmark on entry, retries errors, rejects malformed data and cancels stale results across modes", async () => {
  const dom = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost", pretendToBeVisual: true });
  for (const [name, value] of Object.entries({ window: dom.window, document: dom.window.document, navigator: dom.window.navigator,
    HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true })) {
    Object.defineProperty(globalThis, name, { configurable: true, value });
  }
  const previousFetch = globalThis.fetch; const previousMode = process.env.NEXT_PUBLIC_USE_MOCK;
  process.env.NEXT_PUBLIC_USE_MOCK = "false";
  const received: AbortSignal[] = []; let releaseFirst!: (response: Response) => void; let releaseStale!: (response: Response) => void;
  const report = structuredClone(demoBenchmark); report.conditions.base_model_name = "test-model-v1";
  report.conditions.dataset_source = "Contract transport test; not real research results";
  report.methods[0].evidence_anchor_accuracy = 0.5; report.methods[1].evidence_anchor_accuracy = 0.75;
  report.methods[0].avg_latency_sec = 2; report.methods[1].avg_latency_sec = 4;
  globalThis.fetch = async (input, init) => {
    const path = new URL(String(input)).pathname;
    if (path.endsWith("/health")) throw new TypeError("health service unavailable");
    assert.ok(path.endsWith("/eval/summary"), "Unexpected request " + path);
    assert.equal(init?.cache, "no-store"); received.push(init!.signal!);
    if (received.length === 1) return new Promise<Response>(resolve => { releaseFirst = resolve; });
    if (received.length === 2) return Response.json(report);
    if (received.length === 3) { const invalid = structuredClone(report); invalid.methods[0].ac_agreement_rate = 2; return Response.json(invalid); }
    if (received.length === 4) return new Promise<Response>(resolve => { releaseStale = resolve; });
    const empty = structuredClone(report); empty.methods = []; return Response.json(empty);
  };
  const { createRoot } = await import("react-dom/client");
  const { default: Workbench } = await import("../src/components/Workbench");
  const container = dom.window.document.getElementById("root")!; const root = createRoot(container);
  async function waitFor(predicate: () => boolean) {
    for (let i = 0; i < 60; i++) { if (predicate()) return; await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)); }); }
    assert.fail("UI did not settle: " + container.textContent?.slice(-1400));
  }
  async function click(element: Element) { assert.ok(element); await act(async () => { element.dispatchEvent(new dom.window.MouseEvent("click", { bubbles: true })); }); }
  function button(text: string) { return [...container.querySelectorAll("button")].find(item => item.textContent?.trim() === text)!; }
  try {
    await act(async () => root.render(createElement(Workbench)));
    await waitFor(() => (container.textContent || "").includes("后端未连接"));
    assert.equal(received.length, 0); // Ordinary audit work does not fetch benchmark data.
    await click(button("AC 评测与透明度"));
    assert.equal(received.length, 1);
    assert.equal(container.querySelector(".benchmark-panel")!.getAttribute("aria-busy"), "true");
    assert.equal(button("刷新评测摘要").disabled, true);
    await act(async () => releaseFirst(new Response("retry", { status: 503 })));
    await waitFor(() => !!container.querySelector(".benchmark-load-error"));
    assert.match(container.querySelector(".benchmark-load-error")!.textContent!, /503/);
    assert.equal(container.querySelector(".benchmark-report"), null);
    await click(button("刷新评测摘要"));
    await waitFor(() => !!container.querySelector(".benchmark-chart-grid"));
    assert.equal(received.length, 2);
    assert.equal(container.querySelectorAll(".benchmark-metric-card").length, 5);
    assert.equal(container.querySelector<HTMLElement>('[data-metric="evidence_anchor_accuracy"] [data-method="youjukeping_agent"] .benchmark-bar-fill')!.style.width, "75%");
    assert.match(container.querySelector(".benchmark-meta")!.textContent!, /test-model-v1/);
    const definitionLink = container.querySelector(".benchmark-definition-link") as HTMLAnchorElement;
    const target = dom.window.document.getElementById(definitionLink.hash.slice(1))!;
    assert.ok(target); definitionLink.focus(); assert.equal(dom.window.document.activeElement, definitionLink);
    await click(button("刷新评测摘要"));
    await waitFor(() => !!container.querySelector(".benchmark-load-error"));
    assert.match(container.querySelector(".benchmark-load-error")!.textContent!, /有效的评测摘要/);
    assert.equal(container.querySelector(".benchmark-chart-grid"), null); // A refresh failure cannot show stale charts as current.
    await click(button("刷新评测摘要"));
    assert.equal(received.length, 4); assert.equal(received[3].aborted, false);
    await click(button("离线演示预览"));
    await waitFor(() => !!container.querySelector(".benchmark-origin")?.textContent?.includes("离线回归"));
    assert.equal(received[3].aborted, true);
    assert.match(container.querySelector(".benchmark-meta")!.textContent!, /offline-adapter/);
    assert.deepEqual([...container.querySelectorAll(".benchmark-counts dd")].map(item => item.firstChild?.textContent), ["3", "6", "5", "1"]);
    const stale = structuredClone(report); stale.conditions.dataset_source = "LATE RESULT MUST NOT APPEAR";
    await act(async () => releaseStale(Response.json(stale)));
    assert.doesNotMatch(container.textContent || "", /LATE RESULT/);
    assert.equal(received.length, 4); // Offline mode uses no network.
    await click(button("核查工作台"));
    assert.equal(container.querySelector(".benchmark-panel"), null);
    await click(button("AC 评测与透明度"));
    await waitFor(() => !!container.querySelector(".benchmark-report"));
    assert.equal(received.length, 4);
    await click(button("连接真实后端"));
    await waitFor(() => !!container.querySelector(".benchmark-empty"));
    assert.equal(received.length, 5);
    assert.equal(container.querySelector(".benchmark-chart-grid"), null);
    assert.ok(container.querySelector(".benchmark-conditions"));
  } finally {
    await act(async () => root.unmount()); dom.window.close(); globalThis.fetch = previousFetch;
    if (previousMode === undefined) delete process.env.NEXT_PUBLIC_USE_MOCK; else process.env.NEXT_PUBLIC_USE_MOCK = previousMode;
  }
});
