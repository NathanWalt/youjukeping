"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { createApiClient } from "../lib/api";
import type { AuditResult, HumanReviewActionRequest, HumanReviewRecord } from "../lib/contracts";
import { safeSourceUrl } from "../lib/evidence";
import { actionStatus, orderedReviews, reviewActions, reviewStatusLabels } from "../lib/humanReview";

export interface ReviewControls {
  api: ReturnType<typeof createApiClient>; disabled: boolean;
  onBusyChange: (busy: boolean) => void;
  onStatusChange: (auditId: string, status: AuditResult["human_review_status"]) => void;
}
interface Props extends ReviewControls {
  result: AuditResult; records: HumanReviewRecord[];
  onRecordsChange: (records: HumanReviewRecord[]) => void;
}

export default function HumanReviewGate({ result, records, api, disabled, onBusyChange, onStatusChange, onRecordsChange }: Props) {
  const id = useId();
  const [claimId, setClaimId] = useState("");
  const [action, setAction] = useState<HumanReviewActionRequest["action"]>("approve");
  const [note, setNote] = useState(""); const [url, setUrl] = useState("");
  const [historyState, setHistoryState] = useState<"loading" | "ready" | "error">("loading");
  const [saving, setSaving] = useState(false); const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null); const [expanded, setExpanded] = useState(false);
  const controller = useRef<AbortController | null>(null);
  const submitting = useRef(false);
  const loadHistory = useCallback(async () => {
    controller.current?.abort();
    const active = new AbortController(); controller.current = active;
    setHistoryState("loading"); setError(null);
    try {
      const items = await api.fetchReviewHistory(result.audit_id, active.signal);
      if (!active.signal.aborted) {
        const history = orderedReviews(items);
        onRecordsChange(history); setHistoryState("ready");
        const latest = history.at(-1);
        if (latest) onStatusChange(result.audit_id, actionStatus(latest.action));
      }
    } catch (reason) {
      if (!active.signal.aborted) { setHistoryState("error"); setError(reason instanceof Error ? reason.message : "日志读取失败。"); }
    }
  }, [api, result.audit_id, onRecordsChange, onStatusChange]);
  useEffect(() => { void loadHistory(); return () => controller.current?.abort(); }, [loadHistory]);
  useEffect(() => () => { onBusyChange(false); }, [onBusyChange]);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current || disabled || historyState !== "ready") return;
    const payload: HumanReviewActionRequest = { audit_id: result.audit_id, claim_id: claimId || null, action, reviewer_note: note.trim(),
      supplemental_evidence_url: action === "supplement_evidence" ? url.trim() : null };
    if (!payload.reviewer_note) { setError("请填写核验依据或纠错说明。"); return; }
    if (action === "supplement_evidence" && !safeSourceUrl(payload.supplemental_evidence_url)) { setError("请填写有效的公开 HTTP(S) 文献链接，不含账户凭据。"); return; }
    const active = new AbortController(); controller.current = active;
    submitting.current = true; setSaving(true); onBusyChange(true); setError(null); setNotice(null);
    try {
      const receipt = await api.submitHumanReview(payload, active.signal);
      if (active.signal.aborted) return;
      onRecordsChange(orderedReviews([...records, receipt]));
      onStatusChange(result.audit_id, actionStatus(receipt.action));
      setNotice(api.mode === "mock" ? "演示操作已记录在本页内存，刷新或切换模式后不保留。" : "后端已确认保存本次复核操作。");
      setNote(""); setUrl(""); setExpanded(true);
    } catch (reason) {
      if (!active.signal.aborted) {
        setError(`${reason instanceof Error ? reason.message : "提交失败。"} 未确认保存，请先刷新日志核对，避免重复提交。`);
        setHistoryState("error");
      }
    } finally {
      submitting.current = false;
      if (!active.signal.aborted) { setSaving(false); onBusyChange(false); }
    }
  }

  const history = orderedReviews(records); const latest = history.at(-1);
  const status = latest ? actionStatus(latest.action) : result.human_review_status;
  return <section className="human-review-gate" data-required={result.ethics_report.requires_human_review} aria-labelledby={`${id}-title`}>
    <div className="review-heading"><h3 id={`${id}-title`}>人工复核与责任确认</h3><span className="review-status" role="status" data-status={status}>{reviewStatusLabels[status]}</span></div>
    <p className="review-reason">{result.ethics_report.requires_human_review ? "已触发人工复核门控：" : "本次未触发强制复核，可主动核验："}{result.ethics_report.human_review_reason || "请结合原文与实验条件核验。"}</p>
    <p className="field-hint">状态徽标表示最近一次操作，不代表所有争议均已核验。纠错与补充证据不会自动重跑核查或改写机器结论；采纳仍由复核者承担判断责任。</p>
    {api.mode === "mock" && <p className="source-boundary">离线复核仅模拟交互，不写入后端审计库。</p>}
    {historyState === "loading" && <p role="status">正在读取复核日志…</p>}
    {error && <p className="review-error" role="alert">{error}</p>}
    {notice && <p className="review-success" role="status">{notice}</p>}
    <form onSubmit={event => void submit(event)}>
      <fieldset disabled={disabled || saving || historyState !== "ready"}>
        <label htmlFor={`${id}-scope`}>复核范围</label><select id={`${id}-scope`} value={claimId} onChange={event => setClaimId(event.target.value)}><option value="">整次核查（全部争议）</option>{result.verdicts.map((verdict, index) => <option key={verdict.claim_id} value={verdict.claim_id}>争议 {index + 1}：{verdict.original_statement}</option>)}</select>
        <label htmlFor={`${id}-action`}>复核操作</label><select id={`${id}-action`} value={action} onChange={event => setAction(event.target.value as typeof action)}>{Object.entries(reviewActions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
        <label htmlFor={`${id}-note`}>{action === "reject_with_correction" ? "纠错说明（必填）" : "核验依据 / 补充说明（必填）"}</label><textarea id={`${id}-note`} required rows={3} value={note} onChange={event => setNote(event.target.value)} placeholder="说明已核对的原文、实验条件或系统误判及更正理由" />
        {action === "supplement_evidence" && <><label htmlFor={`${id}-url`}>公开文献链接（必填）</label><input id={`${id}-url`} type="url" required value={url} onChange={event => setUrl(event.target.value)} placeholder="https://…" /><p className="field-hint">仅接收公开 HTTP(S) 链接；链接和说明会进入审计记录，请勿填入匿名身份或私密信息。前端不会自动抓取或验证文献内容。</p></>}
        <button className="button primary" type="submit">{saving ? "正在保存复核…" : reviewActions[action]}</button>
      </fieldset>
    </form>
    <div className="review-history-heading"><h4>人工复核与纠错审计日志时间线</h4><button type="button" className="button secondary small" disabled={disabled || saving || historyState === "loading"} onClick={() => void loadHistory()}>刷新复核日志</button></div>
    <details open={expanded} onToggle={event => setExpanded(event.currentTarget.open)}><summary>查看复核历史（{history.length} 条）</summary>
      {history.length ? <ol className="review-history">{history.map(record => {
        const link = safeSourceUrl(record.supplemental_evidence_url);
        return <li key={record.record_id}><strong>{reviewActions[record.action]}</strong><span>{record.claim_id ? `争议 ${record.claim_id}` : "整次核查"}</span><time dateTime={record.created_at}>{record.created_at}</time><p>{record.reviewer_note}</p>{link ? <a href={link} target="_blank" rel="noopener noreferrer">查看补充文献</a> : record.supplemental_evidence_url && <p>补充链接格式无效，请人工核验。</p>}<small>记录 {record.record_id}</small></li>;
      })}</ol> : <p className="field-hint">{historyState === "ready" ? "尚无复核记录。" : "尚未确认历史记录，请刷新后核对。"}</p>}
    </details>
    <p className="field-hint">核查 ID：{result.audit_id}。日志来自{api.mode === "mock" ? "本页演示内存" : "后端接口"}；共享契约未提供复核者身份或防篡改证明。</p>
  </section>;
}
