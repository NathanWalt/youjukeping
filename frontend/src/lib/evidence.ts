import type { EvidenceAnchor } from "./contracts";

export interface SourceTexts { paperTitle: string; paperText: string; reviewText: string }
export type QuoteLocation = { status: "matched"; start: number; end: number } | { status: "missing" | "ambiguous" };

function utf16Offset(text: string, codePointOffset: number): number | null {
  let points = 0; let units = 0;
  for (const character of text) {
    if (points === codePointOffset) return units;
    points++; units += character.length;
  }
  return points === codePointOffset ? units : null;
}

export function locateEvidence(text: string, anchor: EvidenceAnchor): QuoteLocation {
  const quote = anchor.quote;
  if (!quote.trim()) return { status: "missing" };
  if (anchor.char_span) {
    const [from, to] = anchor.char_span;
    if (Number.isInteger(from) && Number.isInteger(to) && from >= 0 && to > from) {
      // Python offsets count code points, while JS slices count UTF-16 units.
      const start = utf16Offset(text, from); const end = utf16Offset(text, to);
      if (start !== null && end !== null && text.slice(start, end) === quote) return { status: "matched", start, end };
      if (text.slice(from, to) === quote) return { status: "matched", start: from, end: to };
    }
  }
  const start = text.indexOf(quote);
  if (start < 0) return { status: "missing" };
  if (text.indexOf(quote, start + 1) >= 0) return { status: "ambiguous" };
  return { status: "matched", start, end: start + quote.length };
}

export function safeSourceUrl(value?: string | null): string | null {
  if (!value) return null;
  try { const url = new URL(value); return ["https:", "http:"].includes(url.protocol) && !url.username && !url.password ? url.href : null; }
  catch { return null; }
}

export function anchorPosition(anchor: EvidenceAnchor): string {
  return [anchor.section, anchor.page && anchor.page > 0 ? `p.${anchor.page}` : null].filter(Boolean).join(" · ") || "位置未提供";
}

export const sourceLabels: Record<EvidenceAnchor["source_type"], string> = {
  target_paper: "目标论文原文", review_comment: "审稿意见原文", external_literature: "外部文献摘录",
};
