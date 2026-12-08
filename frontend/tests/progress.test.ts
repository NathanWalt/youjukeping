import assert from "node:assert/strict";
import test from "node:test";
import type { SSEProgressEvent } from "../src/lib/contracts";
import { auditStages, closeProgress, formatElapsed, initialProgress, recordProgress } from "../src/lib/auditProgress";

function event(index: number, status: SSEProgressEvent["status"] = "running", detail = "progress"): SSEProgressEvent {
  return { ...auditStages[index], step_index: index + 1, total_steps: 6, status, detail, timestamp: "2000-01-01T00:00:00Z" };
}

test("six independent stages start pending and use local receipt times", () => {
  const original = initialProgress();
  const running = recordProgress(original, event(0), 1000);
  assert.equal(running.length, 6); assert.equal(running[0].startedAt, 1000);
  assert.equal(running[0].status, "running"); assert.equal(original[0].status, "pending");
});

test("stage transitions close previous running stages when only starts are reported", () => {
  const first = recordProgress(initialProgress(), event(0), 1000);
  const second = recordProgress(first, event(1), 1700);
  assert.equal(second[0].status, "completed"); assert.equal(second[0].finishedAt, 1700);
  assert.equal(second[1].status, "running"); assert.equal(second[2].status, "pending");
});

test("completion keeps a stage warning and its explanation visible", () => {
  const warned = recordProgress(initialProgress(), event(2, "warning", "retrieval used cache"), 1000);
  const finished = recordProgress(warned, event(2, "completed"), 2000);
  assert.equal(finished[2].status, "warning"); assert.equal(finished[2].detail, "retrieval used cache");
  assert.equal(finished[2].finishedAt, 2000);
});

test("late running duplicates do not reopen completed stages", () => {
  let progress = recordProgress(initialProgress(), event(0), 1000);
  progress = recordProgress(progress, event(0, "completed"), 1500);
  assert.deepEqual(recordProgress(progress, event(0), 2000), progress);
});

test("cancel and error stop the current timer without completing later stages", () => {
  const progress = recordProgress(initialProgress(), event(1), 1000);
  for (const reason of ["cancelled", "error"] as const) {
    const stopped = closeProgress(progress, reason, 1800);
    assert.equal(stopped[1].status, reason); assert.equal(stopped[1].finishedAt, 1800);
    assert.equal(stopped[2].status, "pending");
  }
});

test("a result marks missing reports explicitly rather than fabricating six completed stages", () => {
  const finished = closeProgress(recordProgress(initialProgress(), event(0), 1000), "result", 1200);
  assert.equal(finished[0].status, "completed");
  assert.ok(finished.slice(1).every(stage => stage.status === "not_reported"));
});

test("an explicit error remains an error even if a result later arrives", () => {
  const error = recordProgress(initialProgress(), event(4, "error"), 1000);
  const finished = closeProgress(error, "result", 1500);
  assert.equal(finished[4].status, "error"); assert.equal(finished[4].finishedAt, 1000);
  assert.equal(formatElapsed(-1), "0.0 秒"); assert.equal(formatElapsed(1250), "1.3 秒");
});
