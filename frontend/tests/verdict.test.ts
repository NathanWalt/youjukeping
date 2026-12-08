import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { JSDOM } from "jsdom";
import VerdictMatrixCard from "../src/components/VerdictMatrixCard";
import AuditEvidencePanel from "../src/components/AuditEvidencePanel";
import type { ClaimVerdict, VerdictLabel } from "../src/lib/contracts";
import { comparisonRows, confidencePercent, verdictLabels } from "../src/lib/verdict";
import { createDemoResult, demoResults } from "../src/lib/mockData";

function render(verdict: ClaimVerdict) {
  const html = renderToStaticMarkup(createElement(VerdictMatrixCard, { verdict, anchors: demoResults[0].evidence_anchors, cutoffDate: "2024-10-01", onSelect() {}, demo: true }));
  return new JSDOM(html).window.document;
}

test("all four verdict labels and confidence endpoints render without inventing percentages", () => {
  for (const label of Object.keys(verdictLabels) as VerdictLabel[]) {
    const document = render({ ...demoResults[0].verdicts[0], verdict: label, confidence: 0 });
    assert.match(document.querySelector(".verdict-badge")!.textContent!, new RegExp(verdictLabels[label].label));
    assert.equal(document.querySelector('[role="meter"]')?.getAttribute("aria-valuenow"), "0");
    assert.match(document.body.textContent || "", /非实测效果/);
  }
  assert.equal(render({ ...demoResults[0].verdicts[0], confidence: 1 }).querySelector('[role="meter"]')?.getAttribute("aria-valuenow"), "100");
  const invalid = render({ ...demoResults[0].verdicts[0], confidence: NaN });
  assert.equal(invalid.querySelector('[role="meter"]'), null);
  assert.match(invalid.body.textContent || "", /未提供有效值/);
  for (const value of [undefined, null, NaN, Infinity, -1, 1.1, "0.8"]) assert.equal(confidencePercent(value), null);
});

test("claim-specific IDs decide evidence direction without forcing equal sides", () => {
  const claim = demoResults[0].verdicts[1];
  const document = render(claim);
  assert.match(document.querySelector('[aria-label="支持该主张"]')!.textContent!, /demo-E1/);
  assert.doesNotMatch(document.querySelector('[aria-label="支持该主张"]')!.textContent!, /demo-E2/);
  assert.match(document.querySelector('[aria-label="反驳或质疑该主张"]')!.textContent!, /demo-E2/);
  const oneSide = render(demoResults[0].verdicts[0]);
  assert.match(oneSide.querySelector('[aria-label="支持该主张"]')!.textContent!, /未返回支持证据/);
});

test("missing referenced anchors stay visible as unresolved text, not fake buttons", () => {
  const document = render({ ...demoResults[0].verdicts[0], supporting_anchor_ids: ["unresolved-A"], compared_papers: [] });
  const group = document.querySelector('[aria-label="支持该主张"]')!;
  assert.match(group.textContent!, /unresolved-A：未返回出处/);
  assert.equal(group.querySelector("button"), null);
  assert.match(document.body.textContent || "", /未返回候选文献/);
});

test("missing matrix dimensions are information gaps rather than comparable defaults", () => {
  const paper = { ...demoResults[0].verdicts[0].compared_papers[0], dimensions: [] };
  const rows = comparisonRows(paper, false);
  assert.equal(rows.length, 4);
  assert.ok(rows.every(row => row.status === "insufficient_info" && row.evidence_anchor_ids.length === 0));
  const document = render({ ...demoResults[0].verdicts[0], compared_papers: [{ ...paper, published_date: null, is_prior_to_cutoff: null }] });
  assert.match(document.body.textContent || "", /公开日期：未提供/);
  assert.match(document.body.textContent || "", /时间关系待核实/);
  assert.equal(document.querySelectorAll("tbody .comparison-status[data-status=insufficient_info]").length, 4);
});

test("citation comparisons include substantive relevance independently of compute comparability", () => {
  const paper = demoResults[1].verdicts[1].compared_papers[0];
  const rows = comparisonRows(paper, true);
  assert.equal(rows.length, 5);
  assert.equal(rows.find(row => row.dimension === "substantive_relevance")?.status, "comparable");
  assert.equal(rows.find(row => row.dimension === "compute_and_protocol")?.status, "insufficient_info");
});

test("custom and changed-window previews discard canned verdicts, references and comparisons", () => {
  for (const request of [{ paper_text: "Custom body" }, { case_id: "demo-missing_baseline", submission_cutoff_date: "2024-01-01" }]) {
    const result = createDemoResult(request);
    assert.equal(result.status, "abstained"); assert.equal(result.verdicts.length, 1);
    assert.equal(result.verdicts[0].verdict, "abstained_insufficient_evidence");
    assert.equal(result.verdicts[0].confidence, 0);
    assert.deepEqual(result.verdicts[0].compared_papers, []);
    assert.deepEqual(result.verdicts[0].supporting_anchor_ids, []);
    assert.deepEqual(result.verdicts[0].opposing_anchor_ids, []);
    assert.deepEqual(result.evidence_anchors, []);
    const html = renderToStaticMarkup(createElement(AuditEvidencePanel, { result, demo: true, onSelect() {} }));
    assert.match(html, /证据不足/); assert.match(html, /没有可定位的证据锚点/);
    assert.doesNotMatch(html, /Synthetic Method/);
  }
});
