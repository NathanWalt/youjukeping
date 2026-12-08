"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { BookOpen, ExternalLink, Quote } from "lucide-react";
import type { EvidenceAnchor } from "../lib/contracts";
import { anchorPosition, locateEvidence, safeSourceUrl, sourceLabels, type SourceTexts } from "../lib/evidence";

export interface AnchorSelection { anchor: EvidenceAnchor; revision: number }
interface Props { materials: SourceTexts; anchors: EvidenceAnchor[]; selection: AnchorSelection | null }
const sources: EvidenceAnchor["source_type"][] = ["target_paper", "review_comment", "external_literature"];

function SourceMeta({ anchor }: { anchor: EvidenceAnchor }) {
  const url = safeSourceUrl(anchor.url);
  return <div className="source-meta"><span>{anchorPosition(anchor)}</span><span>公开日期：{anchor.published_date || "未提供"}</span>{url && <a href={url} target="_blank" rel="noopener noreferrer">查看来源<ExternalLink size={14} aria-hidden="true" /></a>}</div>;
}

export default function SourceEvidenceViewer({ materials, anchors, selection }: Props) {
  const id = useId();
  const [activeSource, setActiveSource] = useState<EvidenceAnchor["source_type"]>("target_paper");
  const focusTarget = useRef<HTMLElement | null>(null);
  const focusedRevision = useRef<number | null>(null);
  const selected = selection?.anchor ?? null;
  const text = activeSource === "target_paper" ? materials.paperText : materials.reviewText;
  const matchingSource = selected?.source_type === activeSource;
  const location = selected && matchingSource && activeSource !== "external_literature" ? locateEvidence(text, selected) : null;

  useEffect(() => { if (selection) setActiveSource(selection.anchor.source_type); }, [selection]);
  useEffect(() => {
    if (!selection || !matchingSource || focusedRevision.current === selection.revision) return;
    const frame = requestAnimationFrame(() => {
      const target = focusTarget.current;
      if (!target) return;
      focusedRevision.current = selection.revision;
      target.focus({ preventScroll: true });
      const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      target.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "center" });
    });
    return () => cancelAnimationFrame(frame);
  }, [selection, matchingSource, activeSource]);

  function moveTab(event: KeyboardEvent<HTMLButtonElement>) {
    const current = sources.indexOf(activeSource);
    let next = current;
    if (event.key === "ArrowRight") next = (current + 1) % sources.length;
    else if (event.key === "ArrowLeft") next = (current + sources.length - 1) % sources.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = sources.length - 1;
    else return;
    event.preventDefault(); setActiveSource(sources[next]);
    document.getElementById(`${id}-${sources[next]}-tab`)?.focus();
  }

  return <section className="panel source-evidence" aria-labelledby={`${id}-title`}>
    <div className="panel-header"><div><span className="eyebrow">CHECK THE SOURCE</span><h2 id={`${id}-title`}><BookOpen size={20} aria-hidden="true" />原文与来源</h2></div><span className="subtle-tag">精确引文核对</span></div>
    <div role="tablist" aria-label="原文来源" className="source-tabs">{sources.map(source => <button type="button" role="tab" key={source} id={`${id}-${source}-tab`} aria-controls={`${id}-panel`} aria-selected={activeSource === source} tabIndex={activeSource === source ? 0 : -1} onKeyDown={moveTab} onClick={() => setActiveSource(source)}>{sourceLabels[source]}</button>)}</div>
    <div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-${activeSource}-tab`} tabIndex={0}>
      {activeSource === "external_literature" ? <>
        <p className="source-boundary">以下仅展示返回的文献摘录，不代表已取得或核验外部全文。</p>
        <div className="source-document external-excerpts">{anchors.filter(anchor => anchor.source_type === "external_literature").map(anchor => <article key={anchor.anchor_id} className="external-excerpt"><h3>{anchor.title}</h3><p className="source-origin">{anchor.venue_or_source}</p><SourceMeta anchor={anchor} />
          <blockquote>{selected?.anchor_id === anchor.anchor_id ? <mark key={selection?.revision} ref={node => { focusTarget.current = node; }} tabIndex={-1} className="evidence-highlight">{anchor.quote}</mark> : anchor.quote}</blockquote>
        </article>)}{!anchors.some(anchor => anchor.source_type === "external_literature") && <p className="source-empty">本次没有返回外部文献摘录。</p>}</div>
      </> : <>
        <h3 className="document-title">{activeSource === "target_paper" ? materials.paperTitle || "目标论文" : "审稿意见"}</h3>
        {selected && matchingSource && <div className="selected-source"><span className="anchor-id"><Quote size={15} aria-hidden="true" />证据 {selected.anchor_id}</span><SourceMeta anchor={selected} /><p className={location?.status === "matched" ? "quote-match" : "quote-warning"} role="status">{location?.status === "matched" ? "已在当前原文中精确定位。" : location?.status === "ambiguous" ? "引文出现多次且位置不明确，请结合章节人工确认。" : "当前原文中未找到该精确引文，请核对版本与章节。"}</p></div>}
        <div className="source-document" aria-label={sourceLabels[activeSource]}>{location?.status === "matched" ? <>{text.slice(0, location.start)}<mark key={selection?.revision} ref={node => { focusTarget.current = node; }} tabIndex={-1} className="evidence-highlight">{text.slice(location.start, location.end)}</mark>{text.slice(location.end)}</> : text || <span className="source-empty">未提供该来源的原文。</span>}</div>
        {selected && matchingSource && location?.status !== "matched" && <div ref={node => { focusTarget.current = node; }} tabIndex={-1} className="unmatched-quote"><strong>返回的引文 · 待核验</strong><blockquote>{selected.quote}</blockquote></div>}
      </>}
    </div>
  </section>;
}
