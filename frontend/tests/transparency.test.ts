import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { JSDOM } from "jsdom";
import MethodTransparency from "../src/components/MethodTransparency";
import { defaultEthicsConfig, draftFromCase, emptyDraft } from "../src/lib/auditInput";
import { demoCases, demoResults } from "../src/lib/mockData";

type Props = Parameters<typeof MethodTransparency>[0];
function documentFor(patch: Partial<Props> = {}) {
  const props: Props = { result: null, draft: emptyDraft(), config: null, mode: "real", phase: "idle", notice: null, onBack() {}, ...patch };
  return new JSDOM(renderToStaticMarkup(createElement(MethodTransparency, props))).window.document;
}

test("without a result transparency explains the workflow without invented execution or benchmark statistics", () => {
  const document = documentFor();
  assert.equal(document.querySelectorAll(".transparency-steps li").length, 6);
  assert.match(document.body.textContent!, /尚无当前核查结果/);
  assert.match(document.body.textContent!, /没有报告时，不标记为已验证/);
  assert.equal(document.querySelector(".transparency-record"), null);
  assert.equal(document.querySelector(".transparency-counts"), null);
  assert.equal(document.querySelector(".transparency-guards"), null);
  assert.equal(document.querySelector(".benchmark-chart-grid"), null);
  assert.doesNotMatch(document.body.textContent!, /Vanilla LLM|Full Agent|刷新评测摘要/);
  for (const phase of ["running", "cancelled", "failed"] as const) {
    const other = documentFor({ phase });
    assert.equal(other.querySelector(".transparency-counts"), null);
    assert.match(other.querySelector(".transparency-empty")!.textContent!, phase === "running" ? /正在进行/ : phase === "failed" ? /未成功完成/ : /已取消/);
  }
});

test("current audit uses returned counts and review status while keeping model settings and semantic correctness unverified", () => {
  const result = structuredClone(demoResults[0]);
  result.model_name = "deepseek-v4-pro";
  result.elapsed_ms = 380061;
  result.human_review_status = "supplemented";
  result.verdicts = [
    { ...result.verdicts[0], claim_id: "one", verdict: "supported" },
    { ...result.verdicts[0], claim_id: "two", verdict: "partially_supported" },
    { ...result.verdicts[0], claim_id: "three", verdict: "unsubstantiated" },
  ];
  result.evidence_anchors = result.evidence_anchors.slice(0, 2);
  result.ethics_report.explainability_verified_anchors = 1;
  const document = documentFor({ result, draft: draftFromCase(demoCases[0]), config: defaultEthicsConfig(), phase: "completed" });
  assert.match(document.querySelector(".transparency-record")!.textContent!, /deepseek-v4-pro/);
  assert.match(document.querySelector(".transparency-record")!.textContent!, /6 分 20 秒/);
  assert.match(document.querySelector(".transparency-record")!.textContent!, /已补充证据/);
  assert.deepEqual([...document.querySelectorAll(".transparency-counts strong")].map(x => x.textContent), ["3", "2", "1"]);
  assert.deepEqual([...document.querySelectorAll(".transparency-verdicts strong")].map(x => x.textContent), ["1", "1", "1", "0"]);
  assert.match(document.body.textContent!, /定位不等于引文支持结论/);
  assert.match(document.body.textContent!, /实际运行参数和 token 用量未随结果返回/);
  assert.doesNotMatch(document.body.textContent!, /32768|300 秒|总体准确率为/);
  assert.equal(document.querySelectorAll(".transparency-guards article").length, 6);
});

test("demo, fallback and disabled guards cannot be presented as verified model execution", () => {
  const result = structuredClone(demoResults[0]);
  const config = defaultEthicsConfig();
  for (const key of Object.keys(config) as (keyof typeof config)[]) config[key] = false;
  const disabled = documentFor({ result, config, phase: "completed" });
  assert.equal([...disabled.querySelectorAll(".transparency-guards article")].filter(x => x.textContent!.includes("本次开关已关闭")).length, 6);
  const mock = documentFor({ result, mode: "mock", phase: "completed" });
  assert.match(mock.querySelector(".transparency-notice")!.textContent!, /未执行真实模型/);
  assert.match(mock.querySelector(".transparency-heading .subtle-tag")!.textContent!, /未运行模型/);
  result.model_name = "deepseek-v4-pro + local-rules";
  assert.match(documentFor({ result }).querySelector(".transparency-heading .subtle-tag")!.textContent!, /本地规则或回退/);
  result.model_name = "offline-adapter/no-model";
  assert.match(documentFor({ result }).querySelector(".transparency-heading .subtle-tag")!.textContent!, /样例或离线/);
});

test("source links reject unsafe hosts and credentials and distinguish edited originals from uploaded materials", () => {
  const draft = draftFromCase(demoCases[0]);
  draft.openreviewUrl = "https://openreview.net/forum?id=public-case";
  assert.ok(documentFor({ draft }).querySelector('a[href="https://openreview.net/forum?id=public-case"]'));
  draft.edited = true;
  assert.match(documentFor({ draft }).querySelector(".transparency-source-link")!.textContent!, /编辑前/);
  for (const url of ["javascript:alert(1)", "https://openreview.net.evil.example/forum", "https://user:secret@openreview.net/forum", "http://openreview.net/forum"]) {
    draft.openreviewUrl = url;
    assert.equal(documentFor({ draft }).querySelector(".transparency-source-link"), null);
  }
  draft.source = "custom";
  draft.openreviewUrl = "https://openreview.net/forum?id=stale";
  draft.paperTitle = "<script>shouldNotRun()</script>";
  const custom = documentFor({ draft });
  assert.equal(custom.querySelector(".transparency-source-link"), null);
  assert.equal(custom.querySelector("script"), null);
  assert.match(custom.body.textContent!, /<script>shouldNotRun/);
  assert.match(custom.body.textContent!, /当前材料未关联 PDF 上传回执/);
});

test("cleanup receipts remain visible after result removal without implying upload verification or historical erasure", () => {
  const notice: Props["notice"] = { kind: "success", mode: "real", response: { session_id: "session", purged_files_count: 2, purged_at: "2026-12-09T00:00:00Z", message: "Temporary files cleared" } };
  const document = documentFor({ notice });
  assert.equal(document.querySelector(".transparency-counts"), null);
  assert.match(document.querySelector(".transparency-cleanup")!.textContent!, /后端已确认临时文件清理/);
  assert.match(document.querySelector(".transparency-cleanup")!.textContent!, /2/);
  assert.match(document.body.textContent!, /不等于删除历史审计记录/);
  assert.match(document.body.textContent!, /不能据此确认 PDF 元数据清理/);
  assert.equal(documentFor({ notice, mode: "mock" }).querySelector(".transparency-cleanup"), null);
  const error = documentFor({ notice: { kind: "error", mode: "real", message: "Server did not confirm" } });
  assert.match(error.querySelector('[role="alert"]')!.textContent!, /清理尚未确认/);
  const draft = emptyDraft("custom");
  draft.upload = { sessionId: "upload", fileName: "paper.pdf", pageCount: 2, metadataStripped: false };
  assert.match(documentFor({ draft }).querySelector(".transparency-receipt")!.textContent!, /未确认元数据清理/);
  draft.upload.metadataStripped = true;
  assert.match(documentFor({ draft }).querySelector(".transparency-receipt")!.textContent!, /上传回执已确认 PDF 元数据清理/);
});
