"use client";

import { useId } from "react";
import { Check, CircleHelp, ExternalLink, Minus, ShieldCheck, X } from "lucide-react";
import type { CandidatePaperComparison, ClaimVerdict, ComparabilityStatus, EvidenceAnchor } from "../lib/contracts";
import { safeSourceUrl } from "../lib/evidence";
import { comparabilityLabels, comparisonRows, confidencePercent, verdictLabels } from "../lib/verdict";
import EvidenceAnchorButton from "./EvidenceAnchorButton";

interface Props {
  verdict: ClaimVerdict; anchors: EvidenceAnchor[]; cutoffDate: string;
  selectedId?: string; onSelect: (anchor: EvidenceAnchor) => void; demo: boolean; reviewStatus?: string;
}

function ComparisonStatus({ status }: { status: ComparabilityStatus }) {
  const Icon = status === "comparable" ? Check : status === "incomparable" ? X : status === "partially_comparable" ? Minus : CircleHelp;
  return <span className="comparison-status" data-status={status}><Icon size={14} aria-hidden="true" />{comparabilityLabels[status] ?? "信息不足"}</span>;
}

export default function VerdictMatrixCard({ verdict, anchors, cutoffDate, selectedId, onSelect, demo, reviewStatus }: Props) {
  const id = useId();
  const badge = verdictLabels[verdict.verdict] ?? { label: "判定待核实", english: "Unverified", tone: "abstained" };
  const confidence = confidencePercent(verdict.confidence);
  const anchorById = new Map(anchors.map(anchor => [anchor.anchor_id, anchor]));

  function evidence(ids: string[], compact = false) {
    return [...new Set(ids)].map(anchorId => {
      const anchor = anchorById.get(anchorId);
      if (!anchor) return <span key={anchorId} className="missing-evidence">证据 {anchorId}：未返回出处，待核验</span>;
      return compact ? <button type="button" key={anchorId} className="evidence-chip" aria-label={`查看证据 ${anchorId}`} aria-pressed={selectedId === anchorId} onClick={() => onSelect(anchor)}>证据 {anchorId}</button> : <EvidenceAnchorButton key={anchorId} anchor={anchor} selectedId={selectedId} onSelect={onSelect} />;
    });
  }

  function candidate(paper: CandidatePaperComparison, index: number) {
    const rows = comparisonRows(paper, verdict.dispute_type === "citation_dispute");
    const url = safeSourceUrl(paper.url);
    return <details className="candidate-comparison" key={paper.paper_id} open={index === 0}>
      <summary><span className="candidate-title">{paper.title}</span><ComparisonStatus status={paper.overall_comparability} /></summary>
      <div className="candidate-content"><p className="candidate-authors">{paper.authors_display}</p>
        <div className="candidate-dates"><span>公开日期：{paper.published_date || "未提供"}</span><span>{paper.is_prior_to_cutoff === true ? "截稿前公开" : paper.is_prior_to_cutoff === false ? "非截稿前公开" : "时间关系待核实"}</span>{url && <a href={url} target="_blank" rel="noopener noreferrer">文献来源<ExternalLink size={13} aria-hidden="true" /></a>}</div>
        <div className="comparison-table-scroll" tabIndex={0} role="region" aria-label={`${paper.title}的可比性矩阵`}>
          <table className="comparison-table"><caption>{verdict.dispute_type === "citation_dispute" ? "实验可比性与引用关联" : "四维实验可比性"}</caption><thead><tr><th scope="col">核对维度</th><th scope="col">状态</th><th scope="col">理由与依据</th></tr></thead>
            <tbody>{rows.map(row => <tr key={row.dimension}><th scope="row">{row.label}</th><td><ComparisonStatus status={row.status} /></td><td><p>{row.summary || "未提供具体理由，请人工核验。"}</p>{row.evidence_anchor_ids.length > 0 && <div className="matrix-evidence">{evidence(row.evidence_anchor_ids, true)}</div>}</td></tr>)}</tbody>
          </table>
        </div>
      </div>
    </details>;
  }

  return <article className="verdict-matrix-card" aria-labelledby={`${id}-title`}>
    <div className="verdict-heading"><div><span className="claim-source">{verdict.source === "paper_claim" ? "论文主张" : "审稿意见"} · {verdict.dispute_type === "citation_dispute" ? "引用争议" : "遗漏基线"}</span><h3 id={`${id}-title`}>待核查表述</h3></div><span className="verdict-badge" data-tone={badge.tone}>{badge.label}<small>{badge.english}</small></span></div>
    {reviewStatus && <p className="claim-review-status" role="status">人工复核：{reviewStatus}</p>}
    <blockquote className="claim-statement">{verdict.original_statement}</blockquote>
    <div className="confidence-heading"><span>{demo ? "示例置信度" : "模型置信度"}</span><strong>{confidence === null ? "未提供有效值" : `${confidence}%`}</strong></div>
    {confidence !== null && <div className="confidence-track" role="meter" aria-label={demo ? "示例置信度" : "模型置信度"} aria-valuemin={0} aria-valuemax={100} aria-valuenow={confidence} aria-valuetext={`${confidence}%，不等于判断准确率`}><span style={{ width: `${confidence}%` }} /></div>}
    <p className="confidence-note">{demo ? "人工设定的界面样例数值，非实测效果。" : "模型自报置信度，不等于判断准确率。"}</p>
    <p className="verdict-reasoning">{verdict.reasoning || "未返回判断理由，请结合证据人工核验。"}</p>

    <div className="bidirectional-evidence">
      <section className="evidence-side supporting" aria-label="支持该主张"><h4>支持该主张</h4><div className="anchor-list">{evidence(verdict.supporting_anchor_ids)}</div>{!verdict.supporting_anchor_ids.length && <p className="empty-direction">未返回支持证据。</p>}</section>
      <section className="evidence-side opposing" aria-label="反驳或质疑该主张"><h4>反驳 / 质疑该主张</h4><div className="anchor-list">{evidence(verdict.opposing_anchor_ids)}</div>{!verdict.opposing_anchor_ids.length && <p className="empty-direction">未返回反驳证据。</p>}</section>
    </div>
    <div className="comparability-heading"><h4>{verdict.dispute_type === "citation_dispute" ? "可比性与引用关联核对" : "四维实验可比性矩阵"}</h4><p>投稿截止日：{cutoffDate}。同期工作与可比性以返回的逐项理由为准。</p></div>
    <div className="candidate-list">{verdict.compared_papers.map(candidate)}</div>
    {!verdict.compared_papers.length && <p className="source-empty">本次未返回候选文献的可比性记录。</p>}
    <section className="recommendation-box" aria-label="建设性建议"><h4>{verdict.dispute_type === "citation_dispute" ? "回复与处理建议" : "建设性修订建议"}</h4><p>{verdict.recommendation.trim() || "暂无具体建议，请结合原文人工核验。"}</p></section>
    {verdict.requires_human_verification && <p className="verification-note"><ShieldCheck size={16} aria-hidden="true" />该结论需要结合原文人工核验。</p>}
  </article>;
}
