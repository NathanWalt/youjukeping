import assert from "node:assert/strict";
import test from "node:test";
import { createElement, Fragment, useState, act } from "react";
import { JSDOM } from "jsdom";
import AuditEvidencePanel from "../src/components/AuditEvidencePanel";
import SourceEvidenceViewer, { type AnchorSelection } from "../src/components/SourceEvidenceViewer";
import { demoCases, demoResults } from "../src/lib/mockData";

test("directional evidence and matrix chips switch and highlight the same source viewer", async () => {
  const dom = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost", pretendToBeVisual: true });
  const globals: Record<string, unknown> = { window: dom.window, document: dom.window.document, navigator: dom.window.navigator,
    HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true,
    requestAnimationFrame: dom.window.requestAnimationFrame.bind(dom.window), cancelAnimationFrame: dom.window.cancelAnimationFrame.bind(dom.window) };
  for (const [name, value] of Object.entries(globals)) Object.defineProperty(globalThis, name, { configurable: true, value });
  Object.defineProperty(dom.window, "matchMedia", { value: () => ({ matches: true }) });
  let scrolled: HTMLElement | null = null;
  dom.window.HTMLElement.prototype.scrollIntoView = function () { scrolled = this; };
  const { createRoot } = await import("react-dom/client");
  const container = dom.window.document.getElementById("root")!;
  const root = createRoot(container);
  const result = demoResults[0]; const sample = demoCases[0];
  function Harness() {
    const [selection, setSelection] = useState<AnchorSelection | null>(null);
    return createElement(Fragment, null,
      createElement(SourceEvidenceViewer, { materials: { paperTitle: sample.title, paperText: sample.paper_excerpt, reviewText: sample.review_excerpt }, anchors: result.evidence_anchors, selection }),
      createElement(AuditEvidencePanel, { result, demo: true, selectedId: selection?.anchor.anchor_id, onSelect: anchor => setSelection(previous => ({ anchor, revision: (previous?.revision ?? 0) + 1 })) }),
    );
  }
  async function click(button: Element) {
    await act(async () => { button.dispatchEvent(new dom.window.MouseEvent("click", { bubbles: true })); });
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 25)); });
  }
  try {
    await act(async () => { root.render(createElement(Harness)); });
    const balanced = container.querySelectorAll(".verdict-matrix-card")[1];
    await click(balanced.querySelector('[aria-label="支持该主张"] button')!);
    const a = result.evidence_anchors.find(anchor => anchor.anchor_id === "demo-E1")!;
    const b = result.evidence_anchors.find(anchor => anchor.anchor_id === "demo-E2")!;
    assert.equal(container.querySelector('[role="tab"][aria-selected="true"]')?.textContent, "外部文献摘录");
    assert.equal(container.querySelector("mark")?.textContent, a.quote);
    assert.equal(scrolled, container.querySelector("mark"));
    await click(balanced.querySelector('[aria-label="反驳或质疑该主张"] button')!);
    assert.equal(container.querySelector("mark")?.textContent, b.quote);
    await click(container.querySelector('[aria-label="查看证据 demo-E1"]')!);
    assert.equal(container.querySelector("mark")?.textContent, a.quote);
    assert.equal(dom.window.document.activeElement, container.querySelector("mark"));
  } finally { await act(async () => root.unmount()); dom.window.close(); }
});
