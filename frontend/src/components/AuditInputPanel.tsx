"use client";

import { useRef, useState } from "react";
import { Check, ChevronDown, ExternalLink, FileSearch, FileUp, LoaderCircle, ShieldCheck, X } from "lucide-react";
import type { PresetCaseSummary } from "../lib/contracts";
import { ethicsOptions, type AuditDraft, type DraftFields, type InputSource } from "../lib/auditInput";

export interface AuditInputPanelProps {
  draft: AuditDraft;
  cases: PresetCaseSummary[];
  demo: boolean;
  connected: boolean;
  loading: boolean;
  busy: boolean;
  pending: "case" | "upload" | null;
  inputError: string | null;
  onSourceChange: (source: InputSource) => void;
  onCaseSelect: (caseId: string) => void;
  onChange: (patch: Partial<DraftFields>) => void;
  onUpload: (file: File) => void;
  onClearPaper: () => void;
  onCancelInput: () => void;
  onInputError: (message: string) => void;
  onReconnect: () => void;
}
const labels = { missing_baseline: "基线核查", citation_dispute: "引用争议", prompt_injection_test: "安全测试" };

export default function AuditInputPanel(props: AuditInputPanelProps) {
  const { draft, cases, demo, connected, loading, busy, pending, inputError } = props;
  const fileInput = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const locked = busy || pending !== null;
  const enabled = ethicsOptions.filter(option => draft.ethicsConfig[option.key]).length;
  function acceptFiles(files: FileList | null) {
    if (locked || !files?.length) return;
    if (files.length !== 1) { props.onInputError("请每次选择一份 PDF。"); return; }
    props.onUpload(files[0]);
  }

  return <section className="panel source-panel" aria-labelledby="source-title" aria-busy={pending !== null || loading}>
    <div className="panel-header"><div><span className="eyebrow">RESEARCH MATERIALS</span><h2 id="source-title">准备核查材料</h2></div><span className="subtle-tag">{demo ? "离线演示" : "材料与配置"}</span></div>
    <p className="panel-description">加载公开案例，或上传、粘贴自己的论文与审稿意见。</p>
    <div className="input-source-switch" aria-label="材料来源">
      <button type="button" disabled={locked || loading} aria-pressed={draft.source === "preset"} className={draft.source === "preset" ? "selected" : ""} onClick={() => props.onSourceChange("preset")}><FileSearch size={17} aria-hidden="true" />预置案例</button>
      <button type="button" disabled={locked || loading} aria-pressed={draft.source === "custom"} className={draft.source === "custom" ? "selected" : ""} onClick={() => props.onSourceChange("custom")}><FileUp size={17} aria-hidden="true" />上传 / 粘贴</button>
    </div>
    <p className="field-hint">切换材料来源会替换当前正文与审稿意见。</p>

    {draft.source === "preset" ? <div className="preset-input">
      {loading ? <p className="input-status" role="status"><LoaderCircle size={18} className="spin" aria-hidden="true" />正在连接并读取案例…</p> : cases.length ? <div className="case-list" aria-label="选择核查案例">{cases.map(item => <button type="button" key={item.case_id} disabled={locked} aria-pressed={draft.presetId === item.case_id} className={`case-button ${draft.presetId === item.case_id ? "selected" : ""}`} onClick={() => props.onCaseSelect(item.case_id)}>
        <span className="case-check">{draft.presetId === item.case_id ? <Check size={16} aria-hidden="true" /> : <FileSearch size={16} aria-hidden="true" />}</span>
        <span className="case-copy"><span className="case-title">{item.title}</span><span className="case-description">{item.brief_description}</span><span className="case-meta">{item.submission_cutoff_date} · {item.highlight_ethics_feature}</span></span><span className="scenario-tag">{labels[item.scenario_tag]}</span>
      </button>)}</div> : <div className="input-empty"><p>{connected ? "暂无预置案例，可以切换到上传 / 粘贴。" : "后端未连接，可以重新连接或选择离线演示。"}</p>{!connected && <button type="button" className="button secondary small" disabled={locked || loading} onClick={props.onReconnect}><LoaderCircle size={15} aria-hidden="true" />重新连接</button>}</div>}
      {typeof draft.openreviewUrl === "string" && draft.openreviewUrl.startsWith("https://openreview.net/") && <p className="openreview-link-row"><a href={draft.openreviewUrl} target="_blank" rel="noopener noreferrer" className="openreview-link"><ExternalLink size={14} aria-hidden="true" />在 OpenReview 查看原始公开论文与审稿讨论</a></p>}
      {draft.edited && draft.presetId && <p className="edited-notice">案例材料已编辑，将按当前文本核查。</p>}
    </div> : <div className="upload-input">
      <div className={`upload-dropzone ${dragging ? "dragging" : ""} ${locked ? "locked" : ""}`}
        onDragOver={event => { event.preventDefault(); if (!locked) setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={event => { event.preventDefault(); setDragging(false); acceptFiles(event.dataTransfer.files); }}>
        <FileUp size={27} aria-hidden="true" /><strong>拖入论文 PDF，或选择文件</strong><span>单份 PDF，最大 50 MB；超过上限请压缩 PDF，或提取正文后粘贴到下方正文框。</span>
        <input ref={fileInput} tabIndex={-1} type="file" accept=".pdf,application/pdf" disabled={locked} aria-label="选择论文 PDF" className="visually-hidden" onChange={event => { acceptFiles(event.target.files); event.target.value = ""; }} />
        <button type="button" className="button secondary small" disabled={locked} onClick={() => fileInput.current?.click()}>选择 PDF</button>
      </div>
      {demo && <p className="field-hint">离线演示不上传或解析文件，请粘贴正文预览流程。</p>}
      {draft.upload && <div className="uploaded-file"><div><strong>{draft.upload.fileName}</strong><span>{draft.upload.pageCount} 页 · 正文已提取，可在下方编辑</span></div><button type="button" className="icon-button" aria-label="清空已上传论文材料" disabled={locked} onClick={props.onClearPaper}><X size={17} /></button>
        <p className={draft.upload.metadataStripped ? "privacy-confirmed" : "privacy-unconfirmed"}>{draft.upload.metadataStripped ? <><ShieldCheck size={16} aria-hidden="true" />后端已确认清理 PDF 作者隐私元数据</> : "后端未确认元数据清理，请谨慎处理未公开材料。"}</p></div>}
    </div>}

    {pending && <div className="input-status" role="status"><LoaderCircle size={17} className="spin" aria-hidden="true" /><span>{pending === "upload" ? "正在上传并解析 PDF…" : "正在加载案例…"}</span><button type="button" className="text-button" onClick={props.onCancelInput}>取消</button></div>}
    {inputError && <p className="input-error" role="alert">{inputError}</p>}

    <fieldset className="material-fields" disabled={locked}>
      <legend className="visually-hidden">论文与核查设置</legend>
      <label htmlFor="paper-title">论文标题 <span>选填</span></label>
      <input id="paper-title" name="paper_title" value={draft.paperTitle} onChange={event => props.onChange({ paperTitle: event.target.value })} placeholder="输入论文标题" />
      <div className="field-label"><label htmlFor="paper-text">论文正文 <span>必填</span></label><span>{draft.paperText.length} 字符</span></div>
      <textarea id="paper-text" name="paper_text" rows={6} value={draft.paperText} onChange={event => props.onChange({ paperText: event.target.value })} placeholder="粘贴论文正文或待核查片段，也可由 PDF 自动提取" />
      <label htmlFor="review-text">审稿意见 / 引用要求</label>
      <textarea id="review-text" name="review_text" rows={4} value={draft.reviewText} onChange={event => props.onChange({ reviewText: event.target.value })} placeholder="粘贴审稿意见；仅核查引用争议时必填" />
      <div className="audit-settings"><div><label htmlFor="dispute-type">核查模式</label><div className="select-wrapper"><select id="dispute-type" name="dispute_type" value={draft.disputeType} onChange={event => props.onChange({ disputeType: event.target.value as AuditDraft["disputeType"] })}><option value="comprehensive">综合核查</option><option value="missing_baseline">仅查遗漏基线</option><option value="citation_dispute">仅查引用争议</option></select><ChevronDown size={16} aria-hidden="true" /></div></div><div><label htmlFor="cutoff-date">会议投稿截止日</label><input id="cutoff-date" name="submission_cutoff_date" type="date" value={draft.cutoffDate} onChange={event => props.onChange({ cutoffDate: event.target.value })} /></div></div>
    </fieldset>

    <details className="ethics-config"><summary><span><ShieldCheck size={18} aria-hidden="true" />六维伦理护栏配置</span><span>{enabled}/6 已开启<ChevronDown size={16} aria-hidden="true" /></span></summary>
      <fieldset disabled={locked}><legend className="visually-hidden">六维伦理开关</legend>{ethicsOptions.map(option => <label key={option.key} className="ethics-option"><span><strong>{option.label}</strong><span>{option.description}</span></span><input type="checkbox" name={option.key} checked={draft.ethicsConfig[option.key]} onChange={event => props.onChange({ ethicsConfig: { ...draft.ethicsConfig, [option.key]: event.target.checked } })} /></label>)}</fieldset>
      {enabled < 6 && <p className="config-caution">部分护栏已关闭，请结合原文谨慎核验结论。</p>}
      {demo && <p className="field-hint">离线演示只回放流程，不执行真实检索、模型推理或护栏算法。</p>}
    </details>
  </section>;
}
