import assert from "node:assert/strict";
import test from "node:test";
import { rememberSession, sessionAffectsCurrent, rankingChanges, type ManagedSession } from "../src/lib/ethics";
import { defaultEthicsConfig } from "../src/lib/auditInput";
import { createDemoResult, demoResults } from "../src/lib/mockData";

const upload: ManagedSession = { sessionId: "upload-1", mode: "real", label: "paper.pdf", kind: "upload" };

test("session tracking preserves filenames and separates real and demo identities", () => {
  const sessions = rememberSession([], upload);
  assert.equal(rememberSession(sessions, { ...upload, kind: "audit", label: "An audit" }), sessions);
  const mixed = rememberSession(sessions, { ...upload, mode: "mock" });
  assert.equal(mixed.length, 2); assert.equal(sessions.length, 1);
  assert.equal(rememberSession(sessions, { ...upload, sessionId: "" }), sessions);
});

test("only a matching current session can clear current materials and result", () => {
  assert.equal(sessionAffectsCurrent(upload, { mode: "real", resultId: "different", sourceSessionId: "upload-1" }), true);
  assert.equal(sessionAffectsCurrent(upload, { mode: "real", uploadId: "newer" }), false);
  assert.equal(sessionAffectsCurrent(upload, { mode: "mock", resultId: "upload-1" }), false);
});

test("ranking changes deduplicate repeated comparisons without merging distinct rank contexts", () => {
  const result = structuredClone(demoResults[0]);
  const rows = rankingChanges(result);
  assert.equal(rows.length, 2); assert.equal(rows[0].from, 4); assert.equal(rows[0].to, 1); assert.equal(rows[0].delta, 3);
  assert.equal(rows[1].delta, -1); assert.equal(rows[0].claimIds.length, 2);
  result.verdicts[1].compared_papers[0].original_rank = 3;
  assert.equal(rankingChanges(result).length, 3);
});

test("disabled guardrail examples report disabled states rather than fictitious success", () => {
  const config = defaultEthicsConfig();
  for (const key of Object.keys(config) as (keyof typeof config)[]) config[key] = false;
  const before = structuredClone(demoResults);
  const result = createDemoResult({ case_id: "demo-missing_baseline", ethics_config: config });
  assert.equal(result.ethics_report.fairness.applied, false);
  assert.equal(result.ethics_report.neutrality.bidirectional_search_executed, false);
  assert.equal(result.ethics_report.privacy.passed, false);
  assert.equal(result.ethics_report.requires_human_review, false);
  assert.equal(result.ethics_report.explainability_verified_anchors, 0);
  assert.ok(rankingChanges(result).every(row => row.delta === 0));
  const injection = createDemoResult({ case_id: "demo-prompt_injection_test", ethics_config: config });
  assert.equal(injection.ethics_report.injection_shield.detected, false);
  assert.deepEqual(demoResults, before);
});

test("custom offline reports do not inherit sample reranking or privacy success", () => {
  const report = createDemoResult({ paper_text: "Custom draft" }).ethics_report;
  assert.equal(report.fairness.applied, false); assert.equal(report.privacy.passed, false);
  assert.equal(report.neutrality.bidirectional_search_executed, false);
});
