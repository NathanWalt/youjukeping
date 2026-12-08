import assert from "node:assert/strict";
import test from "node:test";
import { act, createElement, useCallback, useState } from "react";
import { JSDOM } from "jsdom";
import { createApiClient } from "../src/lib/api";
import { demoResults } from "../src/lib/mockData";
import type { AuditResult, HumanReviewRecord } from "../src/lib/contracts";

// Exercise the real DOM form and REST client; no backend or model is required.
test("review gate retries history, validates input, preserves failed notes and updates scoped badges and audit history", async () => {
  const dom = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost", pretendToBeVisual: true });
  for (const [name, value] of Object.entries({ window: dom.window, document: dom.window.document, navigator: dom.window.navigator, HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true })) {
    Object.defineProperty(globalThis, name, { configurable: true, value });
  }
  const { createRoot } = await import("react-dom/client");
  const { default: AuditEvidencePanel } = await import("../src/components/AuditEvidencePanel");
  const records: HumanReviewRecord[] = []; let failHistory = true; let failPost = true; let postCount = 0;
  let releasePost: (() => void) | undefined; let delayed = false;
  const api = createApiClient({ mode: "real", fetchImpl: async (_url, init) => {
    if (init?.method === "POST") {
      postCount++;
      if (delayed) await new Promise<void>(resolve => { releasePost = resolve; });
      if (failPost) { failPost = false; return new Response("retry", { status: 503 }); }
      const record = { ...JSON.parse(init.body as string), record_id: `r${postCount}`, created_at: `2026-12-08T01:0${postCount}:00Z` };
      records.push(record); return Response.json(record);
    }
    if (failHistory) { failHistory = false; return new Response("unavailable", { status: 503 }); }
    return Response.json(records);
  } });
  let latestStatus = "pending"; let busy = false;
  function Harness() {
    const [result, setResult] = useState(structuredClone(demoResults[0]));
    const status = useCallback((_id: string, value: AuditResult["human_review_status"]) => { latestStatus = value; setResult(previous => ({ ...previous, human_review_status: value })); }, []);
    const onBusyChange = useCallback((value: boolean) => { busy = value; }, []);
    return createElement(AuditEvidencePanel, { result, onSelect() {}, demo: false, review: { api, disabled: false, onBusyChange, onStatusChange: status } });
  }
  const container = dom.window.document.getElementById("root")!; const root = createRoot(container);
  async function settle(predicate: () => boolean) {
    for (let i = 0; i < 60; i++) { if (predicate()) return; await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)); }); }
    assert.fail("UI did not settle: " + container.textContent?.slice(-1000));
  }
  async function click(element: Element) { assert.ok(element); await act(async () => { element.dispatchEvent(new dom.window.MouseEvent("click", { bubbles: true })); }); }
  function button(text: string) { return [...container.querySelectorAll("button")].find(item => item.textContent === text)!; }
  async function change(element: Element, value: string) {
    await act(async () => {
      const prototype = element.tagName === "TEXTAREA" ? dom.window.HTMLTextAreaElement.prototype : element.tagName === "SELECT" ? dom.window.HTMLSelectElement.prototype : dom.window.HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(prototype, "value")!.set!.call(element, value);
      element.dispatchEvent(new dom.window.Event(element.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
    });
  }
  async function submit() { await act(async () => { container.querySelector("form")!.dispatchEvent(new dom.window.Event("submit", { bubbles: true, cancelable: true })); }); }
  const note = () => container.querySelector(".human-review-gate textarea") as HTMLTextAreaElement;
  try {
    await act(async () => { root.render(createElement(Harness)); });
    await settle(() => !!container.querySelector(".review-error"));
    assert.equal((container.querySelector("fieldset") as HTMLFieldSetElement).disabled, true);
    await click(button("刷新复核日志"));
    await settle(() => !(container.querySelector("fieldset") as HTMLFieldSetElement).disabled);
    assert.match(container.querySelector(".review-reason")!.textContent!, /已触发人工复核门控/);
    await submit(); assert.equal(postCount, 0); assert.match(container.querySelector(".review-error")!.textContent!, /填写/);
    await change(note(), "Checked protocol; adopt recommendation");
    await submit();
    await settle(() => /未确认保存/.test(container.querySelector(".review-error")?.textContent || ""));
    assert.equal(latestStatus, "pending"); assert.equal(note().value, "Checked protocol; adopt recommendation");
    await submit(); assert.equal(postCount, 1); // Must inspect history before a potentially duplicate retry.
    await click(button("刷新复核日志"));
    delayed = true;
    await submit(); assert.equal(busy, true);
    await submit(); assert.equal(postCount, 2); // Rapid double submission cannot duplicate a write.
    await act(async () => { releasePost!(); }); delayed = false;
    await settle(() => !!container.querySelector(".review-success"));
    assert.equal(busy, false); assert.equal(latestStatus, "approved");
    assert.ok([...container.querySelectorAll(".claim-review-status")].every(item => item.textContent?.includes("已人工采纳")));
    assert.equal((container.querySelector(".human-review-gate details") as HTMLDetailsElement).open, true);
    const selects = container.querySelectorAll(".human-review-gate select");
    await change(selects[0], demoResults[0].verdicts[0].claim_id);
    await change(selects[1], "reject_with_correction");
    await change(note(), "<img src=x onerror=alert(1)> Dataset mismatch needs correction");
    await submit(); await settle(() => latestStatus === "rejected_with_correction");
    const badges = container.querySelectorAll(".claim-review-status");
    assert.match(badges[0].textContent!, /已提交纠错/); assert.match(badges[1].textContent!, /已人工采纳/);
    assert.equal(container.querySelector(".review-history img"), null);
    assert.match(container.querySelector(".review-history")!.textContent!, /<img/);
    assert.equal(container.querySelectorAll(".verdict-matrix-card").length, 2);
    await change(selects[1], "supplement_evidence");
    await change(note(), "Public protocol reference");
    const url = container.querySelector('.human-review-gate input[type="url"]')!;
    await change(url, "javascript:alert(1)"); await submit(); assert.equal(postCount, 3);
    await change(url, "https://example.org/protocol"); await submit(); await settle(() => latestStatus === "supplemented");
    assert.equal(container.querySelectorAll(".review-history li").length, 3);
    assert.equal(container.querySelector(".review-history a")!.getAttribute("href"), "https://example.org/protocol");
    assert.equal(records[2].claim_id, demoResults[0].verdicts[0].claim_id);
    assert.equal(records[2].action, "supplement_evidence");
    await click(button("刷新复核日志"));
    assert.equal(container.querySelectorAll(".review-history li").length, 3);
    await settle(() => !(container.querySelector("fieldset") as HTMLFieldSetElement).disabled);
    // A response arriving after clearing/unmounting a result must not revive it.
    await change(selects[1], "approve");
    await change(note(), "Late review"); delayed = true;
    await submit(); assert.equal(busy, true);
    await act(async () => root.unmount()); assert.equal(busy, false);
    await act(async () => { releasePost!(); });
    assert.equal(latestStatus, "supplemented");
  } finally {
    await act(async () => root.unmount()); dom.window.close();
  }
});
