import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { JSDOM } from "jsdom";
import { createApiClient } from "../src/lib/api";
import { demoBenchmark } from "../src/lib/mockData";
import { metricDisplay, offlineBenchmark, validateBenchmarkSummary, validReferenceCount } from "../src/lib/benchmark";
import { BenchmarkReport } from "../src/components/BenchmarkDashboard";

function fixture() { return structuredClone(demoBenchmark); }
function documentFor(summary = fixture(), demo = false) {
  return new JSDOM(renderToStaticMarkup(createElement(BenchmarkReport, { summary, demo }))).window.document;
}

test("benchmark GET uses the contract route, disables caching and never substitutes offline results", async () => {
  const api = createApiClient({ mode: "real", baseUrl: "http://backend/api/v1/", fetchImpl: async (input, init) => {
    assert.equal(String(input), "http://backend/api/v1/eval/summary");
    assert.ok(!init?.method || init.method === "GET"); assert.equal(init?.cache, "no-store");
    return Response.json(demoBenchmark);
  } });
  assert.deepEqual(await api.fetchBenchmarkSummary(), demoBenchmark);
  await assert.rejects(createApiClient({ mode: "real", fetchImpl: async () => new Response("unavailable", { status: 503 }) }).fetchBenchmarkSummary(), /503/);
  await assert.rejects(createApiClient({ mode: "real", fetchImpl: async () => Response.json({ methods: [] }) }).fetchBenchmarkSummary(), /有效的评测摘要/);
});

test("offline snapshots are isolated clones, network free and cancellation aware", async () => {
  const api = createApiClient({ mode: "mock", fetchImpl: async () => assert.fail("unexpected network") });
  const summary = await api.fetchBenchmarkSummary(); summary.methods[0].ac_agreement_rate = 1;
  summary.conditions.metric_definitions.ac_agreement_rate = "mutated";
  assert.deepEqual(await api.fetchBenchmarkSummary(), demoBenchmark);
  const controller = new AbortController(); controller.abort();
  await assert.rejects(api.fetchBenchmarkSummary(controller.signal), { name: "AbortError" });
  const realController = new AbortController();
  const real = createApiClient({ mode: "real", fetchImpl: async (_input, init) => new Promise((_resolve, reject) => {
    init?.signal?.addEventListener("abort", () => reject(init.signal?.reason), { once: true });
  }) });
  const pending = real.fetchBenchmarkSummary(realController.signal); realController.abort();
  await assert.rejects(pending, { name: "AbortError" });
});

test("malformed counts, methods, definitions and nonfinite values cannot become effect charts", () => {
  const bad: unknown[] = [null, {}, { ...fixture(), conditions: null }];
  for (const key of ["evaluated_papers_count", "evaluated_disputes_count", "excluded_ambiguous_count"] as const) {
    for (const value of [-1, 1.5, Infinity, "6"]) { const summary = fixture(); Object.assign(summary.conditions, { [key]: value }); bad.push(summary); }
  }
  for (const value of [-0.1, 1.1, NaN, Infinity, "0.5"]) { const summary = fixture(); Object.assign(summary.methods[0], { ac_agreement_rate: value }); bad.push(summary); }
  for (const value of [-1, NaN, Infinity]) { const summary = fixture(); summary.methods[0].avg_latency_sec = value; bad.push(summary); }
  const wrongId = fixture(); Object.assign(wrongId.methods[0], { method_id: "other" }); bad.push(wrongId);
  const duplicate = fixture(); duplicate.methods.push(duplicate.methods[0]); bad.push(duplicate);
  const excluded = fixture(); excluded.conditions.excluded_ambiguous_count = 7; bad.push(excluded);
  const date = fixture(); date.conditions.evaluated_at = "not a date"; bad.push(date);
  const definition = fixture(); Object.assign(definition.conditions.metric_definitions, { injected: {} }); bad.push(definition);
  for (const value of bad) assert.throws(() => validateBenchmarkSummary(value), /有效的评测摘要/);
  validateBenchmarkSummary(fixture());
  const empty = fixture(); empty.methods = []; validateBenchmarkSummary(empty);
  const partial = fixture(); partial.methods.pop(); validateBenchmarkSummary(partial);
});

test("zero denominators, absent methods and tiny latency do not produce fabricated percentages", () => {
  const summary = fixture(); const method = summary.methods[0];
  assert.equal(validReferenceCount(summary), 5);
  assert.deepEqual(metricDisplay(summary, method, "ac_agreement_rate"), { text: "20.0%", width: 20 });
  assert.deepEqual(metricDisplay(summary, method, "evidence_anchor_accuracy"), { text: "0 / N/A", width: null });
  summary.conditions.excluded_ambiguous_count = 6;
  assert.deepEqual(metricDisplay(summary, method, "ac_agreement_rate"), { text: "N/A", width: null });
  assert.deepEqual(metricDisplay(summary, undefined, "ac_agreement_rate"), { text: "未返回", width: null });
  method.avg_latency_sec = 0.00001;
  assert.equal(metricDisplay(summary, method, "avg_latency_sec").text, "＜0.001 秒");
  summary.methods.forEach(item => { item.avg_latency_sec = 0; });
  assert.equal(metricDisplay(summary, method, "avg_latency_sec").width, 0);
});

test("offline reports disclose provenance, effective reference counts and all five metric definitions", () => {
  const document = documentFor();
  assert.match(document.querySelector(".benchmark-origin")!.textContent!, /离线回归/);
  assert.match(document.querySelector(".benchmark-disclosure")!.textContent!, /未执行真实模型/);
  assert.equal(document.querySelectorAll(".benchmark-metric-card").length, 5);
  assert.deepEqual([...document.querySelectorAll(".benchmark-counts dd")].map(item => item.firstChild?.textContent), ["3", "6", "5", "1"]);
  assert.equal(document.querySelectorAll('[data-metric="avg_latency_sec"] .benchmark-bar-track').length, 0);
  assert.equal(document.querySelectorAll('[data-metric="ac_agreement_rate"] .benchmark-bar-fill[style="width:20%"]')!.length, 2);
  assert.equal(document.querySelectorAll('.benchmark-bar-track[data-unavailable="true"]').length, 4);
  assert.equal(document.querySelectorAll(".benchmark-definitions dt").length, 6); // Five metrics plus the backend N/A convention.
  for (const link of document.querySelectorAll(".benchmark-definition-link")) assert.ok(document.getElementById(link.getAttribute("href")!.slice(1)));
  assert.match(document.querySelector(".benchmark-limitations")!.textContent!, /不能作为|不得作为/);
});

test("live report uses fixed percentage axes and a separate shared time scale", () => {
  const summary = fixture(); summary.conditions.base_model_name = "test-model-v1";
  summary.methods[0].evidence_anchor_accuracy = 0.5; summary.methods[1].evidence_anchor_accuracy = 0.75;
  summary.methods[0].avg_latency_sec = 2; summary.methods[1].avg_latency_sec = 4;
  assert.equal(offlineBenchmark(summary), false);
  const document = documentFor(summary);
  assert.match(document.querySelector(".benchmark-origin")!.textContent!, /后端返回/);
  assert.equal(document.querySelector<HTMLElement>('[data-metric="evidence_anchor_accuracy"] [data-method="vanilla_llm"] .benchmark-bar-fill')!.style.width, "50%");
  assert.equal(document.querySelector<HTMLElement>('[data-metric="evidence_anchor_accuracy"] [data-method="youjukeping_agent"] .benchmark-bar-fill')!.style.width, "75%");
  assert.equal(document.querySelector<HTMLElement>('[data-metric="avg_latency_sec"] [data-method="vanilla_llm"] .benchmark-bar-fill')!.style.width, "50%");
  assert.match(document.querySelector('[data-metric="avg_latency_sec"] .benchmark-chart-axis')!.textContent!, /4 秒/);
});

test("empty, zero-sample and partial summaries remain explicit; all report text is escaped", () => {
  const summary = fixture(); summary.methods = [];
  const empty = documentFor(summary);
  assert.ok(empty.querySelector(".benchmark-empty")); assert.equal(empty.querySelector(".benchmark-chart-grid"), null);
  assert.ok(empty.querySelector(".benchmark-definitions")); assert.ok(empty.querySelector(".benchmark-conditions"));
  const zero = fixture(); zero.conditions.evaluated_disputes_count = 0; zero.conditions.excluded_ambiguous_count = 0;
  assert.ok(documentFor(zero).querySelector(".benchmark-empty"));
  const partial = fixture(); partial.methods.pop(); partial.conditions.metric_definitions = {};
  partial.conditions.dataset_source = "<img src=x onerror=alert(1)>";
  partial.limitations_note = "<script>alert(1)</script>";
  const document = documentFor(partial);
  assert.equal(document.querySelector("img"), null); assert.equal(document.querySelector("script"), null);
  assert.match(document.querySelector(".benchmark-meta")!.textContent!, /<img/);
  assert.match(document.querySelector(".benchmark-definitions")!.textContent!, /未随摘要返回/);
  assert.equal(document.querySelectorAll('[data-method="youjukeping_agent"] .benchmark-bar-fill').length, 0);
  assert.match(document.querySelector('[data-method="youjukeping_agent"]')!.textContent!, /未返回/);
});
