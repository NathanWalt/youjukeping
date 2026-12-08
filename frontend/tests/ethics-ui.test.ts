import assert from "node:assert/strict";
import test from "node:test";
import { createElement, act } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { JSDOM } from "jsdom";
import EthicsGuardrailLab from "../src/components/EthicsGuardrailLab";
import AuditInputPanel from "../src/components/AuditInputPanel";
import { defaultEthicsConfig, draftFromCase } from "../src/lib/auditInput";
import { demoCases, demoResults, caseSummary } from "../src/lib/mockData";

function reportHtml(result = demoResults[0], config = defaultEthicsConfig()) {
  return renderToStaticMarkup(createElement(EthicsGuardrailLab, { result, config, upload: null, mode: "mock", sessions: [], pendingId: null, notice: null, disabled: false, onPurge() {} }));
}

test("report UI distinguishes disabled or unapplied ranks and renders injected text as plain text", () => {
  const enabled = reportHtml();
  assert.match(enabled, /示例排名变化/); assert.match(enabled, /上升 3 位/); assert.match(enabled, /人工模拟/);
  const unranked = structuredClone(demoResults[0]); unranked.ethics_report.fairness.applied = false;
  const document = new JSDOM(reportHtml(unranked)).window.document;
  assert.match(document.querySelector(".ranking-table")!.textContent!, /未执行/);
  assert.doesNotMatch(document.querySelector(".ranking-table")!.textContent!, /上升/);
  const injection = structuredClone(demoResults[2]);
  injection.ethics_report.injection_shield.sanitized_snippets = ["<script>doNotExecute()</script><img src=x onerror=doNotExecute()>"];
  injection.ethics_report.injection_shield.action_taken = "passed";
  const injected = new JSDOM(reportHtml(injection)).window.document;
  assert.equal(injected.querySelector("script"), null); assert.equal(injected.querySelector("img"), null);
  assert.match(injected.querySelector("pre")!.textContent!, /<script>/);
  assert.match(injected.body.textContent || "", /未报告隔离或阻断/);
  assert.doesNotMatch(injected.body.textContent || "", /报告已隔离净化/);
});

test("a failed cleanup preserves current input; success clears its source session but not an unrelated draft", async () => {
  const dom = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost", pretendToBeVisual: true });
  const globals: Record<string, unknown> = { window: dom.window, document: dom.window.document, navigator: dom.window.navigator,
    HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true,
    requestAnimationFrame: dom.window.requestAnimationFrame.bind(dom.window), cancelAnimationFrame: dom.window.cancelAnimationFrame.bind(dom.window) };
  for (const [name, value] of Object.entries(globals)) Object.defineProperty(globalThis, name, { configurable: true, value });
  Object.defineProperty(dom.window, "matchMedia", { value: () => ({ matches: true }) });
  dom.window.HTMLElement.prototype.scrollIntoView = function () {};
  const previousFetch = globalThis.fetch; const previousMode = process.env.NEXT_PUBLIC_USE_MOCK;
  process.env.NEXT_PUBLIC_USE_MOCK = "false";
  let failCleanup = true;
  const deleted: string[] = [];
  let confirmReview: (() => void) | undefined;
  globalThis.fetch = async (input, init) => {
    const path = new URL(String(input)).pathname;
    if (path.endsWith("/health")) return Response.json({ status: "ok", engine_mode: "real", version: "test" });
    if (path.endsWith("/cases")) return Response.json(demoCases.map(caseSummary));
    if (path.includes("/cases/")) return Response.json(demoCases[0]);
    if (path.endsWith("/sessions/upload")) return Response.json({ session_id: "upload-session", paper_title: "Uploaded draft", page_count: 2, extracted_text: "Original uploaded material", metadata_stripped: true });
    if (path.endsWith("/audit/stream")) {
      assert.equal(JSON.parse(init!.body as string).session_id, "upload-session");
      const result = structuredClone(demoResults[0]); result.session_id = "audit-session";
      return new Response(`event: result\ndata: ${JSON.stringify(result)}\n\n`, { headers: { "Content-Type": "text/event-stream" } });
    }
    if (path.endsWith("/history")) return Response.json([]);
    if (path.endsWith("/reviews/human-action")) {
      await new Promise<void>(resolve => { confirmReview = resolve; });
      return Response.json({ ...JSON.parse(init!.body as string), record_id: "real-review", created_at: "2026-12-08T01:00:00Z" });
    }
    if (path.endsWith("/purge")) {
      assert.equal(init?.method, "DELETE"); const sessionId = path.split("/").at(-2)!; deleted.push(sessionId);
      if (failCleanup) { failCleanup = false; return new Response("retry", { status: 503 }); }
      return Response.json({ session_id: sessionId, purged_files_count: 1, purged_at: "2026-12-08T00:00:00Z", message: "Temporary files cleared" });
    }
    assert.fail("Unexpected request " + path);
  };
  const { createRoot } = await import("react-dom/client");
  const { default: Workbench } = await import("../src/components/Workbench");
  const container = dom.window.document.getElementById("root")!; const root = createRoot(container);
  async function waitFor(predicate: () => boolean) {
    for (let index = 0; index < 40; index++) {
      if (predicate()) return;
      await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)); });
    }
    assert.fail("UI did not settle: " + container.textContent?.slice(-1600));
  }
  async function click(element: Element) { await act(async () => { element.dispatchEvent(new dom.window.MouseEvent("click", { bubbles: true })); }); }
  function button(text: string) { return [...container.querySelectorAll("button")].find(item => item.textContent?.trim() === text)!; }
  try {
    await act(async () => { root.render(createElement(Workbench)); });
    await waitFor(() => (container.querySelector("#paper-text") as HTMLTextAreaElement)?.value === demoCases[0].paper_excerpt);
    await click(button("上传 / 粘贴"));
    const file = new File(["%PDF-1.7\nfixture"], "paper.pdf", { type: "application/pdf" });
    const input = container.querySelector('input[type="file"]')!;
    Object.defineProperty(input, "files", { configurable: true, value: [file] });
    await act(async () => { input.dispatchEvent(new dom.window.Event("change", { bubbles: true })); });
    await waitFor(() => !!container.querySelector('[data-session-id="upload-session"]'));
    assert.match(container.textContent || "", /当前 PDF 上传回执：已确认/);
    await click(button("开始核查"));
    await waitFor(() => !!container.querySelector(".verdict-matrix-card") && !!container.querySelector('[data-session-id="audit-session"]'));
    await waitFor(() => !(container.querySelector(".human-review-gate fieldset") as HTMLFieldSetElement).disabled);
    const reviewNote = container.querySelector(".human-review-gate textarea")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(dom.window.HTMLTextAreaElement.prototype, "value")!.set!.call(reviewNote, "Checked original protocol");
      reviewNote.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    });
    await click(button("核验无误，采纳建议"));
    assert.ok(confirmReview);
    assert.equal(button("开始核查").disabled, true);
    assert.equal(button("离线演示预览").disabled, true);
    assert.equal(button("AC 评测与透明度").disabled, true);
    assert.equal((container.querySelector('[data-session-id="upload-session"] button') as HTMLButtonElement).disabled, true);
    await act(async () => { confirmReview!(); });
    await waitFor(() => !!container.querySelector(".review-success"));
    assert.equal(button("开始核查").disabled, false);
    await click(container.querySelector('[data-session-id="upload-session"] button')!);
    await waitFor(() => !!container.querySelector(".purge-notice.error"));
    assert.equal((container.querySelector("#paper-text") as HTMLTextAreaElement).value, "Original uploaded material");
    assert.ok(container.querySelector(".verdict-matrix-card"));
    await click(container.querySelector('[data-session-id="upload-session"] button')!);
    await waitFor(() => !!container.querySelector(".purge-notice.success"));
    assert.equal(container.querySelector('[data-session-id="upload-session"]'), null);
    assert.equal(container.querySelector(".verdict-matrix-card"), null);
    assert.equal((container.querySelector("#paper-text") as HTMLTextAreaElement).value, "");
    assert.ok(container.querySelector('[data-session-id="audit-session"]'));
    const textarea = container.querySelector("#paper-text") as HTMLTextAreaElement;
    await act(async () => {
      Object.getOwnPropertyDescriptor(dom.window.HTMLTextAreaElement.prototype, "value")!.set!.call(textarea, "A new unrelated draft");
      textarea.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    });
    await click(container.querySelector('[data-session-id="audit-session"] button')!);
    await waitFor(() => !container.querySelector(".session-row"));
    assert.equal((container.querySelector("#paper-text") as HTMLTextAreaElement).value, "A new unrelated draft");
    assert.deepEqual(deleted, ["upload-session", "upload-session", "audit-session"]);
  } finally {
    await act(async () => root.unmount()); dom.window.close(); globalThis.fetch = previousFetch;
    if (previousMode === undefined) delete process.env.NEXT_PUBLIC_USE_MOCK; else process.env.NEXT_PUBLIC_USE_MOCK = previousMode;
  }
});

test("AuditInputPanel renders safe OpenReview links and rejects untrusted or non-string URLs", () => {
  const noop = () => {};
  const summaries = demoCases.map(caseSummary);
  function renderInput(rawUrl: unknown) {
    const draft = draftFromCase({ ...demoCases[0], openreview_url: rawUrl as string });
    return renderToStaticMarkup(createElement(AuditInputPanel, {
      draft, cases: summaries, demo: false, connected: true, loading: false, busy: false, pending: null, inputError: null,
      onSourceChange: noop, onCaseSelect: noop, onChange: noop, onUpload: noop, onClearPaper: noop, onCancelInput: noop, onInputError: noop, onReconnect: noop,
    }));
  }
  const validDoc = new JSDOM(renderInput("https://openreview.net/forum?id=stK7iOPH9Q")).window.document;
  const link = validDoc.querySelector("a.openreview-link") as HTMLAnchorElement | null;
  assert.ok(link);
  assert.equal(link.href, "https://openreview.net/forum?id=stK7iOPH9Q");
  assert.equal(link.target, "_blank");
  assert.equal(link.rel, "noopener noreferrer");

  for (const rejected of ["javascript:alert(1)", "http://openreview.net/forum?id=1", "https://evil.example/openreview.net", 12345, { url: "https://openreview.net/" }, null]) {
    const doc = new JSDOM(renderInput(rejected)).window.document;
    assert.equal(doc.querySelector("a.openreview-link"), null);
  }
});
