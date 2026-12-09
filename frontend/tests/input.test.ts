import assert from "node:assert/strict";
import test from "node:test";
import { buildAuditRequest, defaultEthicsConfig, draftFromCase, editDraft, emptyDraft, MAX_PDF_BYTES, validateDraft, validatePdf } from "../src/lib/auditInput";
import { createDemoResult, demoCases, demoResults } from "../src/lib/mockData";

test("new drafts enable all six guardrails with independent state", () => {
  const first = emptyDraft("custom"); const second = emptyDraft("custom");
  first.ethicsConfig.enable_fairness_rerank = false;
  assert.equal(second.ethicsConfig.enable_fairness_rerank, true);
  assert.equal(Object.values(second.ethicsConfig).filter(Boolean).length, 6);
});

test("loaded case keeps dates and scenario but excludes reference-only data", () => {
  const draft = draftFromCase({ ...demoCases[1], openreview_url: "https://openreview.net/forum?id=stK7iOPH9Q", ac_reference_note: "PRIVATE_AC_REFERENCE" });
  assert.equal(draft.openreviewUrl, "https://openreview.net/forum?id=stK7iOPH9Q");
  const request = buildAuditRequest(draft);
  assert.equal(request.case_id, demoCases[1].case_id);
  assert.equal(request.dispute_type, "citation_dispute");
  assert.equal(request.submission_cutoff_date, "2024-10-01");
  assert.equal(JSON.stringify(request).includes("PRIVATE_AC_REFERENCE"), false);
  assert.equal("openreviewUrl" in request, false);
  assert.equal("openreview_url" in request, false);
});

test("edited preset text is sent without case_id so backend cannot reload the old input", () => {
  const draft = draftFromCase(demoCases[0]);
  const edited = editDraft(draft, { paperText: "A revised comparison claim.", reviewText: "" });
  const request = buildAuditRequest(edited);
  assert.equal(request.case_id, undefined);
  assert.equal(request.paper_text, "A revised comparison claim.");
  assert.equal(request.review_text, "");
  assert.equal(draft.paperText, demoCases[0].paper_excerpt);
  assert.equal(editDraft(draft, { paperText: draft.paperText }).edited, false);
});

test("settings and every ethics toggle are transmitted without changing case text identity", () => {
  const draft = draftFromCase(demoCases[0]);
  const config = defaultEthicsConfig();
  config.enable_bidirectional_neutrality = false; config.enable_prompt_injection_shield = false;
  const edited = editDraft(draft, { disputeType: "comprehensive", cutoffDate: "2024-09-15", ethicsConfig: config });
  const request = buildAuditRequest(edited);
  assert.equal(request.case_id, demoCases[0].case_id);
  assert.equal(request.dispute_type, "comprehensive");
  assert.equal(request.submission_cutoff_date, "2024-09-15");
  assert.deepEqual(request.ethics_config, config);
  assert.notEqual(request.ethics_config, config);
});

test("custom uploaded material carries its session and exact current text", () => {
  const draft = { ...emptyDraft("custom"), paperTitle: " My paper ", paperText: "First page\\nSecond page", upload: { sessionId: "sess-live", fileName: "paper.pdf", pageCount: 2, metadataStripped: true } };
  const request = buildAuditRequest(draft);
  assert.equal(request.session_id, "sess-live"); assert.equal(request.case_id, undefined);
  assert.equal(request.paper_title, "My paper"); assert.equal(request.paper_text, draft.paperText);
  assert.equal("upload" in request, false); assert.equal("metadataStripped" in request, false);
});

test("empty materials, missing citation comments and invalid calendar dates block requests", () => {
  assert.throws(() => buildAuditRequest(emptyDraft("custom")), /正文/);
  const valid = { ...emptyDraft("custom"), paperText: "Paper excerpt" };
  assert.deepEqual(validateDraft(valid), []);
  assert.throws(() => buildAuditRequest({ ...valid, disputeType: "citation_dispute" }), /引用争议/);
  for (const date of ["", "2024-02-30", "2023-02-29", "2024-13-01", "not-a-date"]) {
    assert.throws(() => buildAuditRequest({ ...valid, cutoffDate: date }), /截止日期/);
  }
  assert.deepEqual(validateDraft({ ...valid, cutoffDate: "2024-02-29" }), []);
});

test("PDF checks reject invalid types, empty content, oversized files and bad signatures", async () => {
  await assert.rejects(validatePdf(new File(["%PDF-1.7"], "paper.txt", { type: "text/plain" })), /PDF 文件/);
  await assert.rejects(validatePdf(new File([], "paper.pdf")), /文件为空/);
  await assert.rejects(validatePdf(new File([new Uint8Array(MAX_PDF_BYTES + 1)], "paper.pdf")), /50 MB.*压缩 PDF.*提取正文.*粘贴/);
  await assert.rejects(validatePdf(new File(["hello"], "paper.pdf")), /不是有效的 PDF/);
  await validatePdf(new File(["%PDF-1.7"], "PAPER.PDF"));
});

test("PDF uploads accept files up to and including 50 MB", async () => {
  assert.equal(MAX_PDF_BYTES, 50 * 1024 * 1024);
  const header = "%PDF-1.7\n";
  await validatePdf(new File([header, new Uint8Array(MAX_PDF_BYTES - header.length)], "paper.pdf", { type: "application/pdf" }));
});

test("edited and custom offline inputs never reuse unrelated evidence anchors", () => {
  const before = structuredClone(demoResults);
  const result = createDemoResult({ paper_title: "Edited title", paper_text: "Edited body", submission_cutoff_date: "2024-09-15" });
  assert.equal(result.paper_title, "Edited title"); assert.equal(result.case_id, null);
  assert.equal(result.verdicts[0].original_statement, "Edited body");
  assert.equal(result.submission_cutoff_date, "2024-09-15");
  assert.deepEqual(result.evidence_anchors, []);
  assert.equal(result.ethics_report.explainability_verified_anchors, 0);
  assert.match(result.verdicts[0].reasoning, /仅回放/);
  assert.deepEqual(demoResults, before);
});
