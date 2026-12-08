"use client";

import { ArrowDown, ArrowUp, CircleAlert, Fingerprint, ListChecks, LoaderCircle, Minus, Scale, ShieldCheck, ShieldX, Trash2 } from "lucide-react";
import { reviewStatusLabels } from "../lib/humanReview";
import type { AuditResult, EthicsConfig } from "../lib/contracts";
import type { UploadedDocument } from "../lib/auditInput";
import { rankingChanges, type ManagedSession, type PurgeNotice } from "../lib/ethics";

interface Props {
  result: AuditResult | null; config: EthicsConfig | null; upload: UploadedDocument | null;
  mode: "real" | "mock"; sessions: ManagedSession[]; pendingId: string | null;
  notice: PurgeNotice | null; disabled: boolean; onPurge: (session: ManagedSession) => void;
}
const riskLabels = { none: "无", low: "低", medium: "中", high: "高" };

export default function EthicsGuardrailLab({ result, config, upload, mode, sessions, pendingId, notice, disabled, onPurge }: Props) {
  const demo = mode === "mock";
  const report = result?.ethics_report;
  const ranks = result ? rankingChanges(result) : [];
  const shield = report?.injection_shield;
  const privacy = report?.privacy;
  const injectionAction = shield?.action_taken === "sanitized_and_isolated" ? "报告已隔离净化" : shield?.action_taken === "blocked" ? "报告已阻断" : shield?.detected ? "未报告隔离或阻断，请人工核验" : "未报告注入风险";
  function disabledNote(key: keyof EthicsConfig) { return config?.[key] === false ? <span className="guard-disabled">本次未启用</span> : null; }

  return <section className="ethics-lab" id="ethics-lab" aria-labelledby="ethics-lab-title">
    <div className="ethics-lab-heading"><div><span className="eyebrow">ETHICS IN PRACTICE</span><h2 id="ethics-lab-title">伦理护栏与会话隐私</h2></div><span className="subtle-tag">{demo ? "人工演示" : report ? "本次核查报告" : "等待核查报告"}</span></div>
    <p className="ethics-lab-description">{demo ? "人工模拟的报告与排名变化，未执行真实重排、注入检测或文件处理。" : "执行状态以本次返回报告为准，开启开关不代表护栏已成功执行。"}</p>
    <div className={`guardrail-grid ${report ? "" : "awaiting-report"}`}>
      {report && <>
        <article className="guardrail-card"><h3><Scale size={19} aria-hidden="true" />双向中立取证{disabledNote("enable_bidirectional_neutrality")}</h3><p className="guard-state">{report.neutrality.bidirectional_search_executed ? demo ? "样例：已双向取证" : "报告已执行双向取证" : "未报告执行双向取证"}</p><dl className="guard-stats"><div><dt>支持证据</dt><dd>{report.neutrality.supporting_evidence_count}</dd></div><div><dt>反驳证据</dt><dd>{report.neutrality.opposing_evidence_count}</dd></div><div><dt>中立表述</dt><dd>{report.neutrality.neutral_tone_verified ? "报告通过" : "待核验"}</dd></div></dl><p className="guard-detail">{report.neutrality.summary}</p></article>
        <article className="guardrail-card"><h3><ListChecks size={19} aria-hidden="true" />去名气公平重排{disabledNote("enable_fairness_rerank")}</h3><p className="guard-state">{report.fairness.applied ? demo ? "样例：已重排" : "报告已执行重排" : "未执行公平重排"}</p><p className="guard-detail">{report.fairness.explanation}</p><dl className="guard-stats"><div><dt>报告名次变动</dt><dd>{report.fairness.rank_changes_count}</dd></div><div><dt>提权新近或低引工作</dt><dd>{report.fairness.promoted_new_or_low_citation_count}</dd></div></dl>
          {ranks.length ? <div className="ranking-scroll" role="region" tabIndex={0} aria-label="公平重排前后对比"><table className="ranking-table"><caption>{demo ? "示例排名变化" : "候选文献排名变化"}</caption><thead><tr><th scope="col">候选文献</th><th scope="col">默认</th><th scope="col">公平重排</th><th scope="col">变化</th></tr></thead><tbody>{ranks.map(row => <tr key={row.key}><th scope="row">{row.title}<small>争议 {row.claimIds.join("、")}</small></th><td>{row.from === null ? "未提供" : `#${row.from}`}</td><td>{!report.fairness.applied ? "未执行" : row.to === null ? "未提供" : `#${row.to}`}</td><td>{!report.fairness.applied || row.delta === null ? "—" : <span className="rank-change" data-direction={row.delta > 0 ? "up" : row.delta < 0 ? "down" : "same"}>{row.delta > 0 ? <ArrowUp size={15} aria-hidden="true" /> : row.delta < 0 ? <ArrowDown size={15} aria-hidden="true" /> : <Minus size={15} aria-hidden="true" />}{row.delta === 0 ? "保持" : `${row.delta > 0 ? "上升" : "下降"} ${Math.abs(row.delta)} 位`}</span>}</td></tr>)}</tbody></table></div> : <p className="guard-detail">未返回候选文献的排序记录。</p>}
        </article>
        <article className="guardrail-card injection-card" data-detected={shield!.detected} role={shield!.detected ? "alert" : undefined}><h3>{shield!.detected ? <ShieldX size={19} aria-hidden="true" /> : <ShieldCheck size={19} aria-hidden="true" />}文档提示注入{disabledNote("enable_prompt_injection_shield")}</h3><p className="guard-state">{shield!.detected ? "报告检测到提示注入片段" : config?.enable_prompt_injection_shield === false ? "本次未启用提示注入护栏" : "未报告注入风险"}</p><p className="guard-detail">风险级别：{riskLabels[shield!.risk_level]} · {injectionAction}</p>
          {shield!.matched_patterns.length > 0 && <div className="injection-patterns">{shield!.matched_patterns.map((pattern, index) => <code key={index}>{pattern}</code>)}</div>}
          {shield!.sanitized_snippets.length > 0 && <details className="injection-snippets" open><summary>查看报告的隔离片段（{shield!.sanitized_snippets.length}）</summary>{shield!.sanitized_snippets.map((snippet, index) => <pre key={index}>{snippet}</pre>)}</details>}
        </article>
      </>}
      <article className="guardrail-card"><h3><Fingerprint size={19} aria-hidden="true" />隐私与匿名保护{disabledNote("enable_privacy_sanitization")}</h3>{privacy ? <><p className="guard-state">{privacy.passed ? "报告隐私检查通过" : "隐私检查待核验"}</p><dl className="guard-stats"><div><dt>身份推断拦截</dt><dd>{privacy.deanonymization_blocked ? "报告已拦截" : "未报告"}</dd></div><div><dt>文本脱敏项</dt><dd>{privacy.redacted_items_count}</dd></div><div><dt>报告元数据清理</dt><dd>{privacy.metadata_stripped ? "已确认" : "未确认"}</dd></div></dl>{privacy.notes.map((note, index) => <p key={index} className="guard-detail">{note}</p>)}</> : <p className="guard-detail">核查后展示匿名保护与文本脱敏报告。</p>}
        <p className="upload-privacy-receipt">{upload ? `当前 PDF 上传回执：${upload.metadataStripped ? "已确认元数据清理" : "未确认元数据清理"}` : "当前材料未关联 PDF 上传。"}</p>
      </article>
      {report && <>
        <article className="guardrail-card"><h3><ListChecks size={19} aria-hidden="true" />可解释性与弃答{disabledNote("enable_strict_evidence_anchor")}</h3><dl className="guard-stats"><div><dt>报告核验锚点</dt><dd>{report.explainability_verified_anchors}</dd></div><div><dt>无依据降级 / 弃答</dt><dd>{report.ungrounded_claims_downgraded}</dd></div></dl><p className="guard-detail">原文和外部摘录可在下方逐项核对；数量来自本次报告。</p></article>
        <article className="guardrail-card"><h3><ShieldCheck size={19} aria-hidden="true" />责任与人工复核{disabledNote("enable_human_review_gate")}</h3><p className="guard-state">{report.requires_human_review ? "需要人工复核" : "未触发强制复核"}</p><p className="guard-detail">最近复核状态：{result ? reviewStatusLabels[result.human_review_status] : "未返回"}。实际记录见结论区下方的人工复核操作台。</p><p className="guard-detail">{report.human_review_reason}</p><p className="guard-detail">{report.assistant_disclaimer}</p></article>
      </>}
    </div>
    <section className="session-cleanup" aria-labelledby="cleanup-title"><div className="cleanup-heading"><div><h3 id="cleanup-title"><Trash2 size={18} aria-hidden="true" />{demo ? "本地演示会话清理" : "会话临时文件清理"}</h3><p>{demo ? "仅清除本页演示会话及对应展示，不上传或物理删除文件。" : "向后端请求删除指定会话的临时上传与缓存；不代表清除历史审计记录或服务端备份。"}</p></div><span>{sessions.length} 个待清理会话</span></div>
      {sessions.map(session => <div key={session.sessionId} className="session-row" data-session-id={session.sessionId}><div><strong>{session.label}</strong><code title={session.sessionId}>{session.sessionId}</code></div><button type="button" className="button secondary small" aria-label={`清理会话 ${session.label}`} disabled={disabled || pendingId !== null} onClick={() => onPurge(session)}>{pendingId === session.sessionId ? <LoaderCircle size={16} className="spin" aria-hidden="true" /> : <Trash2 size={16} aria-hidden="true" />}{pendingId === session.sessionId ? "正在清理" : demo ? "清除演示会话" : "清理临时文件"}</button></div>)}
      {!sessions.length && <p className="guard-detail">暂无可清理会话。上传 PDF 或完成核查后，将列出本页确认的会话。</p>}
      <p className="cleanup-scope">切换案例仍保留待清理会话；刷新页面后的临时文件回收由后端管理。</p>
      {notice && notice.mode === mode && (notice.kind === "error" ? <div className="purge-notice error" role="alert"><CircleAlert size={18} aria-hidden="true" /><div><strong>清理未确认</strong><p>{notice.message}</p><p>本页材料与结果仍保留，可重试。</p></div></div> : <div className="purge-notice success" role="status"><ShieldCheck size={18} aria-hidden="true" /><div><strong>{demo ? "演示会话已清除" : "后端已确认清理"}</strong><p>{demo ? "真实文件删除数" : "本次删除临时文件数"}：{notice.response.purged_files_count} · {notice.response.purged_at}</p><p>{notice.response.message}</p></div></div>)}
    </section>
  </section>;
}
