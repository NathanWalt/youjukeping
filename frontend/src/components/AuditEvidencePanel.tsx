"use client";

import { Quote } from "lucide-react";
import type { AuditResult, EvidenceAnchor } from "../lib/contracts";
import { anchorPosition, sourceLabels } from "../lib/evidence";

interface Props { result: AuditResult; selectedId?: string; onSelect: (anchor: EvidenceAnchor) => void; demo: boolean }

export default function AuditEvidencePanel({ result, selectedId, onSelect, demo }: Props) {
  return <section className="panel audit-evidence" aria-labelledby="evidence-title">
    <span className="eyebrow">REVIEW WITH EVIDENCE</span><h2 id="evidence-title">评议与证据位置</h2>
    {demo && <p className="source-boundary">人工构造的交互样例，不构成真实学术评议。</p>}
    {result.verdicts.map(verdict => <article className="brief-verdict" key={verdict.claim_id}><h3>待核查表述</h3><blockquote>{verdict.original_statement}</blockquote><p>{verdict.reasoning}</p></article>)}
    {!result.verdicts.length && <p className="source-empty">本次未返回争议判断。</p>}
    <h3 className="anchor-list-title">点击证据，核对左侧来源</h3>
    <div className="anchor-list">{result.evidence_anchors.map(anchor => <button type="button" key={anchor.anchor_id} className="anchor-button" aria-pressed={selectedId === anchor.anchor_id} onClick={() => onSelect(anchor)}><span><Quote size={15} aria-hidden="true" />证据 {anchor.anchor_id}</span><strong>{sourceLabels[anchor.source_type]}</strong><span>{anchorPosition(anchor)}</span><q>{anchor.quote}</q></button>)}</div>
    {!result.evidence_anchors.length && <p className="source-empty">没有可定位的证据锚点，请保留判断并补充原文。</p>}
    <p className="audit-model">模型：{result.model_name}</p>
  </section>;
}
