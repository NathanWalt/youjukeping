import type { AuditResult, SessionPurgeResponse } from "./contracts";

export interface ManagedSession { sessionId: string; mode: "real" | "mock"; label: string; kind: "upload" | "audit" }
export type PurgeNotice =
  | { kind: "success"; mode: "real" | "mock"; response: SessionPurgeResponse }
  | { kind: "error"; mode: "real" | "mock"; message: string };

export function rememberSession(current: ManagedSession[], entry: ManagedSession): ManagedSession[] {
  if (!entry.sessionId.trim()) return current;
  const existing = current.find(item => item.sessionId === entry.sessionId && item.mode === entry.mode);
  if (!existing) return [...current, entry];
  // Keep the recognizable PDF filename when its session later produces an audit.
  if (existing.kind === "upload") return current;
  return current.map(item => item === existing ? entry : item);
}

export function sessionAffectsCurrent(entry: ManagedSession, context: {
  mode: "real" | "mock"; uploadId?: string | null; resultId?: string | null; sourceSessionId?: string | null;
}): boolean {
  return entry.mode === context.mode && [context.uploadId, context.resultId, context.sourceSessionId].includes(entry.sessionId);
}

export interface RankChange {
  key: string; title: string; from: number | null; to: number | null; delta: number | null; claimIds: string[];
}
export function rankingChanges(result: AuditResult): RankChange[] {
  const rows = new Map<string, RankChange>();
  for (const verdict of result.verdicts) for (const paper of verdict.compared_papers) {
    const key = JSON.stringify([paper.paper_id, paper.original_rank, paper.fairness_reranked_rank]);
    const existing = rows.get(key);
    if (existing) { if (!existing.claimIds.includes(verdict.claim_id)) existing.claimIds.push(verdict.claim_id); continue; }
    const from = Number.isInteger(paper.original_rank) && paper.original_rank > 0 ? paper.original_rank : null;
    const to = Number.isInteger(paper.fairness_reranked_rank) && paper.fairness_reranked_rank > 0 ? paper.fairness_reranked_rank : null;
    rows.set(key, { key, title: paper.title, from, to, delta: from !== null && to !== null ? from - to : null, claimIds: [verdict.claim_id] });
  }
  return [...rows.values()];
}
