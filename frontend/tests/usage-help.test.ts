import assert from "node:assert/strict";
import test from "node:test";
import { act, createElement } from "react";
import { JSDOM } from "jsdom";
import { caseSummary, demoCases } from "../src/lib/mockData";

test("help beside connection status explains each use without changing inputs or issuing audit requests", async () => {
  const dom = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost", pretendToBeVisual: true });
  for (const [name, value] of Object.entries({ window: dom.window, document: dom.window.document, navigator: dom.window.navigator,
    HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true })) {
    Object.defineProperty(globalThis, name, { configurable: true, value });
  }
  // JSDOM does not implement native dialog methods; browser tests exercise actual modality and Esc.
  Object.defineProperty(dom.window.HTMLDialogElement.prototype, "showModal", { configurable: true, value: function () { this.setAttribute("open", ""); } });
  Object.defineProperty(dom.window.HTMLDialogElement.prototype, "close", { configurable: true, value: function () { this.removeAttribute("open"); this.dispatchEvent(new dom.window.Event("close")); } });
  const previousFetch = globalThis.fetch; const previousMode = process.env.NEXT_PUBLIC_USE_MOCK;
  process.env.NEXT_PUBLIC_USE_MOCK = "false";
  const requests: string[] = [];
  globalThis.fetch = async input => {
    const path = new URL(String(input)).pathname; requests.push(path);
    if (path.endsWith("/health")) return Response.json({ status: "ok", engine_mode: "real", version: "test" });
    if (path.endsWith("/cases")) return Response.json(demoCases.map(caseSummary));
    if (path.includes("/cases/")) return Response.json(demoCases[0]);
    assert.fail("Opening help must not trigger an extra request: " + path);
  };
  const { createRoot } = await import("react-dom/client");
  const { default: Workbench } = await import("../src/components/Workbench");
  const container = dom.window.document.getElementById("root")!; const root = createRoot(container);
  async function waitFor(predicate: () => boolean) {
    for (let i = 0; i < 60; i++) { if (predicate()) return; await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)); }); }
    assert.fail("UI did not settle");
  }
  async function click(element: Element) { assert.ok(element); await act(async () => { element.dispatchEvent(new dom.window.MouseEvent("click", { bubbles: true })); }); }
  function button(text: string) { return [...container.querySelectorAll("button")].find(item => item.textContent?.trim() === text)!; }
  const paperValue = () => (container.querySelector("#paper-text") as HTMLTextAreaElement).value;
  try {
    await act(async () => root.render(createElement(Workbench)));
    await waitFor(() => paperValue() === demoCases[0].paper_excerpt);
    const before = requests.length;
    const input = paperValue();
    const trigger = container.querySelector<HTMLButtonElement>('.header-tools button[aria-label="使用帮助"]')!;
    const dialog = container.querySelector<HTMLDialogElement>("dialog")!;
    assert.match(container.querySelector(".header-tools")!.textContent!, /真实引擎已连接/);
    assert.equal(dialog.open, false);
    assert.equal(trigger.getAttribute("aria-haspopup"), "dialog");
    assert.equal(trigger.getAttribute("aria-controls"), dialog.id);
    assert.equal(trigger.getAttribute("aria-expanded"), "false");
    await click(trigger);
    assert.equal(dialog.open, true);
    assert.equal(trigger.getAttribute("aria-expanded"), "true");
    assert.deepEqual([...dialog.querySelectorAll(".usage-help-scenarios h3")].map(item => item.textContent), ["论文自查", "辅助审稿", "核验已有审稿意见", "引用争议"]);
    const sections = [...dialog.querySelectorAll(".usage-help-scenarios section")];
    assert.match(sections[0].textContent!, /审稿意见可留空/);
    assert.match(sections[0].textContent!, /综合核查/);
    assert.match(sections[2].textContent!, /原始审稿意见/);
    assert.match(sections[3].textContent!, /此模式下必填/);
    assert.match(dialog.querySelector(".usage-help-common")!.textContent!, /关闭模型思考/);
    const closeControl = dialog.querySelector('[aria-label="关闭使用帮助"]')!;
    assert.equal(dom.window.document.activeElement, closeControl);
    await act(async () => { closeControl.dispatchEvent(new dom.window.KeyboardEvent("keydown", { key: "Tab", shiftKey: true, bubbles: true, cancelable: true })); });
    assert.equal(dom.window.document.activeElement, button("知道了"));
    await act(async () => { button("知道了").dispatchEvent(new dom.window.KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true })); });
    assert.equal(dom.window.document.activeElement, closeControl);
    assert.equal(paperValue(), input);
    assert.equal(requests.length, before);
    await click(dialog.querySelector('[aria-label="关闭使用帮助"]')!);
    assert.equal(dialog.open, false);
    assert.equal(trigger.getAttribute("aria-expanded"), "false");
    assert.equal(dom.window.document.activeElement, trigger);
    await click(trigger);
    await click(button("知道了"));
    assert.equal(dialog.open, false);
    assert.equal(dom.window.document.activeElement, trigger);
    assert.equal(paperValue(), input);
    await click(button("离线演示预览"));
    await waitFor(() => container.querySelector(".connection-badge")!.textContent!.includes("离线演示"));
    const beforeDemoHelp = requests.length;
    await click(trigger);
    assert.equal(dialog.open, true);
    assert.equal(requests.length, beforeDemoHelp);
    await click(button("知道了"));
  } finally {
    await act(async () => root.unmount()); dom.window.close(); globalThis.fetch = previousFetch;
    if (previousMode === undefined) delete process.env.NEXT_PUBLIC_USE_MOCK; else process.env.NEXT_PUBLIC_USE_MOCK = previousMode;
  }
});
