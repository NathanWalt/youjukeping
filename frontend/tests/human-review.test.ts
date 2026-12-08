import assert from "node:assert/strict";
import test from "node:test";
import { createApiClient } from "../src/lib/api";
import type { AuditResult, HumanReviewActionRequest, HumanReviewRecord } from "../src/lib/contracts";
import { demoCases } from "../src/lib/mockData";
import { claimReviewStatus, orderedReviews, validateReviewRequest } from "../src/lib/humanReview";

const payload: HumanReviewActionRequest = { audit_id: "audit/a", claim_id: "claim1", action: "reject_with_correction", reviewer_note: "Dataset mismatch" };
const record: HumanReviewRecord = { ...payload, record_id: "r1", created_at: "2026-12-08T01:00:00Z" };
test("real review routes preserve scope, note and evidence; encode history IDs", async () => {
  const calls: string[] = [];
  const api = createApiClient({ mode: "real", baseUrl: "http://backend/api/v1", fetchImpl: async (input, init) => {
    calls.push(String(input));
    if (init?.method === "POST") { assert.deepEqual(JSON.parse(init.body as string), payload); return Response.json(record); }
    return Response.json([record]);
  } });
  assert.deepEqual(await api.submitHumanReview(payload), record);
  assert.deepEqual(await api.fetchReviewHistory(payload.audit_id), [record]);
  assert.deepEqual(calls, ["http://backend/api/v1/reviews/human-action", "http://backend/api/v1/reviews/audit%2Fa/history"]);
});
test("unconfirmed or wrong-scope receipts and malformed history cannot count as saved", async () => {
  for (const bad of [{ ...record, audit_id: "other" }, { ...record, claim_id: null }, { ...record, action: "approve" }, { ...record, reviewer_note: "other" }, { ...record, created_at: "bad" }]) {
    const api = createApiClient({ mode: "real", fetchImpl: async () => Response.json(bad) });
    await assert.rejects(api.submitHumanReview(payload), /匹配|有效/);
  }
  const api = createApiClient({ mode: "real", fetchImpl: async () => Response.json({ records: [] }) });
  await assert.rejects(api.fetchReviewHistory("audit/a"), /有效/);
});
test("corrections need a reason and supplementation needs a public web URL", () => {
  assert.throws(() => validateReviewRequest({ ...payload, reviewer_note: "  " }), /说明/);
  for (const url of ["javascript:alert(1)", "file:///private", "https://user:secret@example.org", "not a URL"]) {
    assert.throws(() => validateReviewRequest({ ...payload, action: "supplement_evidence", supplemental_evidence_url: url }), /HTTP/);
  }
  validateReviewRequest({ ...payload, action: "supplement_evidence", supplemental_evidence_url: "https://arxiv.org/abs/1234" });
});
test("claim status honors later scoped operations without approving other claims", () => {
  const first: HumanReviewRecord = { ...record, action: "approve", claim_id: null };
  const second: HumanReviewRecord = { ...record, record_id: "r2", created_at: "2026-12-08T02:00:00Z", action: "supplement_evidence" };
  assert.equal(claimReviewStatus([record], "other"), "pending");
  assert.equal(claimReviewStatus([second, first], "claim1"), "supplemented");
  assert.equal(claimReviewStatus([second, first], "other"), "approved");
  assert.equal(orderedReviews([second, first, second]).length, 2);
});
test("offline reviews are isolated, cloned and removed with their session", async () => {
  const api = createApiClient({ mode: "mock", mockStepDelayMs: 0, fetchImpl: async () => assert.fail("offline network") });
  let result!: AuditResult;
  await api.streamAudit({ case_id: demoCases[0].case_id }, () => {}, value => { result = value; }, error => assert.fail(error.message));
  const request = { ...payload, audit_id: result.audit_id, claim_id: result.verdicts[0].claim_id };
  for (const action of ["approve", "reject_with_correction", "supplement_evidence"] as const) {
    await api.submitHumanReview({ ...request, action, supplemental_evidence_url: action === "supplement_evidence" ? "https://example.org/paper" : null });
  }
  const history = await api.fetchReviewHistory(result.audit_id); assert.equal(history.length, 3);
  history[0].reviewer_note = "mutated";
  assert.equal((await api.fetchReviewHistory(result.audit_id))[0].reviewer_note, payload.reviewer_note);
  assert.equal(result.human_review_status, "pending"); // Review events do not rewrite the original result.
  await assert.rejects(api.submitHumanReview({ ...request, claim_id: "missing" }), /争议/);
  await assert.rejects(createApiClient({ mode: "mock" }).fetchReviewHistory(result.audit_id), /未找到/);
  await api.purgeSession(result.session_id);
  await assert.rejects(api.fetchReviewHistory(result.audit_id), /未找到/);
  await assert.rejects(api.submitHumanReview(request), /未找到/);
});
test("caller cancellation prevents mock review writes", async () => {
  const api = createApiClient({ mode: "mock" }); const controller = new AbortController(); controller.abort();
  await assert.rejects(api.submitHumanReview(payload, controller.signal), { name: "AbortError" });
});
