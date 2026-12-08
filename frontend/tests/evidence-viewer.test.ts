import assert from "node:assert/strict";
import test from "node:test";
import { createElement, act } from "react";
import { JSDOM } from "jsdom";
import SourceEvidenceViewer from "../src/components/SourceEvidenceViewer";
import { demoCases, demoResults } from "../src/lib/mockData";

test("selecting evidence switches tabs, focuses and scrolls exact quotes, including repeat clicks", async () => {
  const dom = new JSDOM("<!doctype html><html><body><div id='root'></div></body></html>", { url: "http://localhost", pretendToBeVisual: true });
  const globals: Record<string, unknown> = {
    window: dom.window, document: dom.window.document, navigator: dom.window.navigator,
    HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true,
    requestAnimationFrame: dom.window.requestAnimationFrame.bind(dom.window),
    cancelAnimationFrame: dom.window.cancelAnimationFrame.bind(dom.window),
  };
  for (const [name, value] of Object.entries(globals)) Object.defineProperty(globalThis, name, { configurable: true, value });
  Object.defineProperty(dom.window, "matchMedia", { configurable: true, value: () => ({ matches: true }) });
  const scrolled: HTMLElement[] = [];
  dom.window.HTMLElement.prototype.scrollIntoView = function () { scrolled.push(this); };
  const { createRoot } = await import("react-dom/client");
  const container = dom.window.document.getElementById("root")!;
  const root = createRoot(container);
  const sample = demoCases[0]; const anchors = demoResults[0].evidence_anchors;
  const materials = { paperTitle: sample.title, paperText: sample.paper_excerpt, reviewText: sample.review_excerpt };
  const review = anchors.find(anchor => anchor.source_type === "review_comment")!;
  const external = anchors.find(anchor => anchor.source_type === "external_literature")!;
  const paper = anchors.find(anchor => anchor.source_type === "target_paper")!;
  async function render(selection: Parameters<typeof SourceEvidenceViewer>[0]["selection"], source = materials) {
    await act(async () => { root.render(createElement(SourceEvidenceViewer, { materials: source, anchors, selection })); });
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 25)); });
  }
  try {
    await render(null);
    assert.equal(container.querySelector('[role="tab"][aria-selected="true"]')?.textContent, "目标论文原文");
    await render({ anchor: review, revision: 1 });
    assert.equal(container.querySelector('[role="tab"][aria-selected="true"]')?.textContent, "审稿意见原文");
    assert.equal(container.querySelector("mark")?.textContent, review.quote);
    assert.equal(scrolled.at(-1), container.querySelector("mark"));
    assert.equal(dom.window.document.activeElement, container.querySelector("mark"));
    const oldMark = container.querySelector("mark"); const count = scrolled.length;
    await render({ anchor: review, revision: 2 });
    assert.equal(scrolled.length, count + 1); assert.notEqual(container.querySelector("mark"), oldMark);
    await render({ anchor: external, revision: 3 });
    assert.equal(container.querySelector('[role="tab"][aria-selected="true"]')?.textContent, "外部文献摘录");
    assert.equal(container.querySelector("mark")?.textContent, external.quote);
    assert.match(container.textContent || "", /不代表已取得或核验外部全文/);
    await render({ anchor: paper, revision: 4 }, { ...materials, paperText: "A different version without the quote." });
    assert.equal(container.querySelector("mark"), null);
    assert.match(container.textContent || "", /未找到该精确引文/);
    assert.equal(scrolled.at(-1), container.querySelector(".unmatched-quote"));
    const selectedTab = container.querySelector('[role="tab"][aria-selected="true"]')!;
    await act(async () => { selectedTab.dispatchEvent(new dom.window.KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true })); });
    assert.equal(container.querySelector('[role="tab"][aria-selected="true"]')?.textContent, "外部文献摘录");
    assert.equal(dom.window.document.activeElement, container.querySelector('[role="tab"][aria-selected="true"]'));
  } finally { await act(async () => root.unmount()); dom.window.close(); }
});
