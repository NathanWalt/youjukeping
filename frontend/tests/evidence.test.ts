import assert from "node:assert/strict";
import test from "node:test";
import type { EvidenceAnchor } from "../src/lib/contracts";
import { anchorPosition, locateEvidence, safeSourceUrl } from "../src/lib/evidence";

const anchor: EvidenceAnchor = { anchor_id: "test-A1", source_type: "target_paper", title: "Test", venue_or_source: "Test fixture", quote: "原文证据", stance: "neutral" };

test("a unique verbatim quote is located without fuzzy rewriting", () => {
  const text = "前言。原文证据。后文。";
  assert.deepEqual(locateEvidence(text, anchor), { status: "matched", start: 3, end: 7 });
  assert.deepEqual(locateEvidence("原文 证据", anchor), { status: "missing" });
});

test("ambiguous repeated quotes require a valid span", () => {
  const text = "原文证据，重复的原文证据";
  assert.deepEqual(locateEvidence(text, anchor), { status: "ambiguous" });
  const start = text.lastIndexOf(anchor.quote);
  assert.deepEqual(locateEvidence(text, { ...anchor, char_span: [start, start + anchor.quote.length] }), { status: "matched", start, end: start + anchor.quote.length });
});

test("Python code point offsets correctly locate non-BMP characters in JS", () => {
  const text = "😀前言：😀方法提供证据。";
  const quote = "😀方法";
  const start = text.indexOf(quote);
  const pointStart = Array.from(text.slice(0, start)).length;
  assert.deepEqual(locateEvidence(text, { ...anchor, quote, char_span: [pointStart, pointStart + Array.from(quote).length] }), { status: "matched", start, end: start + quote.length });
});

test("bad spans fall back only to unique exact matches, blank quotes never highlight", () => {
  const text = "前文原文证据";
  assert.deepEqual(locateEvidence(text, { ...anchor, char_span: [1000, 2000] }), { status: "matched", start: 2, end: 6 });
  assert.deepEqual(locateEvidence(text, { ...anchor, quote: " " }), { status: "missing" });
  assert.deepEqual(locateEvidence("无此原句", anchor), { status: "missing" });
});

test("source links only allow ordinary HTTP(S) URLs without embedded credentials", () => {
  assert.equal(safeSourceUrl("https://example.org/paper"), "https://example.org/paper");
  for (const url of [null, "javascript:alert(1)", "data:text/html,hello", "/relative", "https://secret@example.org/"]) assert.equal(safeSourceUrl(url), null);
  assert.equal(anchorPosition({ ...anchor, section: "Section 4.2", page: 6 }), "Section 4.2 · p.6");
  assert.equal(anchorPosition(anchor), "位置未提供");
});
