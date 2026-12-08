"use client";

import { useState } from "react";
import HumanReviewGate, { type ReviewControls } from "./HumanReviewGate";
import { claimReviewStatus, reviewStatusLabels } from "../lib/humanReview";
import type { HumanReviewRecord, AuditResult, EvidenceAnchor } from "../lib/contracts";
import VerdictMatrixCard from "./VerdictMatrixCard";
import EvidenceAnchorButton from "./EvidenceAnchorButton";

interface Props { result: AuditResult; selectedId?: string; onSelect: (anchor: EvidenceAnchor) => void; demo: boolean; review?: ReviewControls }

export default function AuditEvidencePanel({ result, selectedId, onSelect, demo, review }: Props) {
  const [records, setRecords] = useState<HumanReviewRecord[] | null>(null);
  const referenced = new Set(result.verdicts.flatMap(verdict => [
    ...verdict.supporting_anchor_ids, ...verdict.opposing_anchor_ids,
    ...verdict.compared_papers.flatMap(paper => paper.dimensions.flatMap(dimension => dimension.evidence_anchor_ids)),
  ]));
  const otherAnchors = result.evidence_anchors.filter(anchor => !referenced.has(anchor.anchor_id));
  return <section className="panel audit-evidence" aria-labelledby="evidence-title">
    <span className="eyebrow">REVIEW WITH EVIDENCE</span><h2 id="evidence-title">核查结论与证据</h2>
    {demo && <p className="source-boundary">人工构造的交互样例，判定、置信度和候选文献均非真实核查结果。</p>}
    {result.verdicts.map(verdict => <VerdictMatrixCard key={verdict.claim_id} verdict={verdict} anchors={result.evidence_anchors} cutoffDate={result.submission_cutoff_date} selectedId={selectedId} onSelect={onSelect} demo={demo} reviewStatus={review ? (records === null ? "日志待读取" : reviewStatusLabels[claimReviewStatus(records, verdict.claim_id)]) : undefined} />)}
    {!result.verdicts.length && <p className="source-empty">本次未返回争议判断。</p>}
    {otherAnchors.length > 0 && <><h3 className="anchor-list-title">其他返回的证据位置</h3><div className="anchor-list">{otherAnchors.map(anchor => <EvidenceAnchorButton key={anchor.anchor_id} anchor={anchor} selectedId={selectedId} onSelect={onSelect} />)}</div></>}
    {!result.evidence_anchors.length && <p className="source-empty">没有可定位的证据锚点，请保留判断并补充原文。</p>}
    {review && <HumanReviewGate {...review} result={result} records={records ?? []} onRecordsChange={setRecords} />}
    <p className="audit-model">模型：{result.model_name}</p>
  </section>;
}
