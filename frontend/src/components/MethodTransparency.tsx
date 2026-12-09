"use client";

import { ArrowLeft, BookOpenCheck, CircleHelp, ExternalLink, ShieldCheck } from "lucide-react";
import type { AuditResult, EthicsConfig, PresetCaseSummary } from "../lib/contracts";
import type { AuditDraft } from "../lib/auditInput";
import type { AuditExecutionMode } from "../lib/api";
import type { PurgeNotice } from "../lib/ethics";
import { reviewStatusLabels } from "../lib/humanReview";
import { safeSourceUrl } from "../lib/evidence";
import { verdictLabels } from "../lib/verdict";

type Phase = "idle" | "running" | "completed" | "cancelled" | "failed";
interface Props {
  result: AuditResult | null;
  draft: AuditDraft;
  caseInfo?: PresetCaseSummary;
  config: EthicsConfig | null;
  mode: "real" | "mock";
  phase: Phase;
  executionMode?: AuditExecutionMode | null;
  notice: PurgeNotice | null;
  onBack: () => void;
}
const steps = [
  ["准备材料", "选择公开案例或上传 PDF，确认论文版本、审稿意见与投稿截止日。"],
  ["提取主张", "分别识别作者主张和审稿要求，保留对应的原文表述。"],
  ["检索文献", "查找支持与反驳材料，核对候选文献的公开时间与来源。"],
  ["比较条件", "对照研究任务、数据集与指标、资源与实验协议，区分可比范围。"],
  ["核验证据", "检查摘录与原文位置，记录隐私、注入隔离和公平重排的执行报告。"],
  ["人工确认", "查看判断与建议，返回原文核对；采纳、纠错或补充公开证据并留痕。"],
];
function elapsed(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) return "未提供";
  if (ms < 1000) return `${Math.round(ms)} 毫秒`;
  const seconds = Math.round(ms / 1000);
  return seconds < 60 ? `${seconds} 秒` : `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`;
}
function recordedAt(value: string): string {
  return Number.isNaN(Date.parse(value)) ? "未提供" : new Date(value).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
}
function sourceLink(value: string | null | undefined): string | null {
  const safe = safeSourceUrl(value);
  if (!safe) return null;
  const url = new URL(safe);
  return url.protocol === "https:" && url.hostname === "openreview.net" ? safe : null;
}

export default function MethodTransparency({ result, draft, caseInfo, config, mode, phase, executionMode, notice, onBack }: Props) {
  const demo = mode === "mock";
  const report = result?.ethics_report;
  const origin = demo ? "离线演示 · 未运行模型" : !result ? "等待本次核查结果"
    : /offline|stub|no-model/i.test(result.model_name) ? "样例或离线结果"
    : /local-rules|fallback/i.test(result.model_name) ? "报告包含本地规则或回退" : "后端返回的模型核查结果";
  const openreview = draft.source === "preset" && draft.presetId ? sourceLink(draft.openreviewUrl) : null;
  const source = draft.source === "preset" ? draft.edited ? "公开案例 · 已编辑材料" : "公开预置案例"
    : draft.upload ? "用户上传 PDF" : "用户粘贴材料";
  const disabled = (key: keyof EthicsConfig) => config?.[key] === false ? "本次开关已关闭；报告状态不作为开启后的验证结果。" : null;
  const stateMessage = phase === "running" ? "核查正在进行，尚未收到最终报告。可返回工作台查看进度或取消。"
    : phase === "failed" ? "本次请求未成功完成，暂无可展示的最终结果。请返回工作台查看错误信息。"
    : phase === "cancelled" ? "本次核查已取消，暂无最终结果。"
    : "尚无当前核查结果。先在工作台完成一次核查，再查看本次运行记录与护栏报告。";
  const shield = report?.injection_shield;
  const activeNotice = notice?.mode === mode ? notice : null;

  return <section className="panel transparency-panel" aria-labelledby="transparency-title">
    <div className="panel-header"><div><span className="eyebrow">METHOD & TRANSPARENCY</span><h2 id="transparency-title">方法与透明度</h2></div><button type="button" className="button secondary small" onClick={onBack}><ArrowLeft size={16} aria-hidden="true" />返回核查工作台</button></div>
    <p className="panel-description">了解核查如何完成、材料来自哪里，以及本次结果需要怎样核验。案例展示用于说明具体能力与边界，不代表总体准确率或效果提升。</p>
    {demo && <p className="transparency-notice" role="note">当前为人工构造的离线演示。运行记录、证据与护栏状态均为交互样例，未执行真实模型、检索或物理文件清理。</p>}

    <section className="transparency-section" aria-labelledby="method-steps-title"><h3 id="method-steps-title"><BookOpenCheck size={19} aria-hidden="true" />从争议到可核验依据</h3><ol className="transparency-steps">{steps.map(([title, description], index) => <li key={title}><span aria-hidden="true">{String(index + 1).padStart(2, "0")}</span><div><h4>{title}</h4><p>{description}</p></div></li>)}</ol></section>

    <section className="transparency-section" aria-labelledby="current-audit-title"><div className="transparency-heading"><h3 id="current-audit-title">本次核查记录</h3><span className="subtle-tag">{origin}</span></div>
      {!result ? <div className="transparency-empty" role="status"><p>{stateMessage}</p><p>这里只展示本页当前核查；切换材料、切换模式或刷新页面后，不会把历史记录自动显示为当前结果。</p><button type="button" className="button secondary small" onClick={onBack}>{phase === "running" ? "查看运行进度" : "前往工作台"}</button></div> : <>
        <dl className="transparency-record"><div><dt>核查论文</dt><dd>{result.paper_title}</dd></div><div><dt>报告模型名</dt><dd className="transparency-model">{result.model_name}</dd></div><div><dt>本次请求模式</dt><dd>{executionMode === "fast" ? "快速核查 · 请求关闭思考" : executionMode === "standard" ? "标准核查 · 按服务配置" : "未记录"}</dd></div><div><dt>引擎报告耗时</dt><dd>{elapsed(result.elapsed_ms)}</dd></div><div><dt>记录时间（北京时间）</dt><dd><time dateTime={result.created_at}>{recordedAt(result.created_at)}</time></dd></div><div><dt>运行状态</dt><dd>{result.status === "blocked_by_ethics" ? "伦理护栏已阻断" : result.status === "abstained" ? "证据不足，已弃答" : "已返回核查结果"}</dd></div><div><dt>人工复核</dt><dd>{reviewStatusLabels[result.human_review_status]}</dd></div></dl>
        <ul className="transparency-counts" aria-label="本次报告数量"><li><strong>{result.verdicts.length}</strong><span>项判断</span></li><li><strong>{result.evidence_anchors.length}</strong><span>个返回证据位置</span></li><li><strong>{report!.explainability_verified_anchors}</strong><span>个引擎报告已定位锚点</span></li></ul>
        <div className="transparency-verdicts" aria-label="本次判断分布">{Object.entries(verdictLabels).map(([key, value]) => <span key={key} data-tone={value.tone}>{value.label}<strong>{result.verdicts.filter(verdict => verdict.verdict === key).length}</strong></span>)}</div>
        <p className="field-hint">以上为本次报告的数量与状态。锚点可定位不等于引文支持结论；置信度和判断数量也不是准确率。</p>
        <button type="button" className="button secondary small" onClick={onBack}>回到工作台核对原文与复核记录</button>
      </>}
    </section>

    <div className="transparency-columns">
      <section className="transparency-section" aria-labelledby="material-scope-title"><h3 id="material-scope-title">材料来源与核查范围</h3><dl className="transparency-source"><div><dt>材料来源</dt><dd>{source}</dd></div><div><dt>当前标题</dt><dd>{draft.paperTitle || "尚未提供材料"}</dd></div><div><dt>投稿截止日</dt><dd>{result?.submission_cutoff_date || draft.cutoffDate || "未设置"}</dd></div><div><dt>提交的材料长度</dt><dd>论文 {draft.paperText.length.toLocaleString("zh-CN")} 字符 · 审稿意见 {draft.reviewText.length.toLocaleString("zh-CN")} 字符</dd></div>{caseInfo && draft.source === "preset" && <div><dt>案例来源说明</dt><dd>{caseInfo.venue}</dd></div>}</dl>
        {openreview && <a className="transparency-source-link" href={openreview} target="_blank" rel="noopener noreferrer"><ExternalLink size={15} aria-hidden="true" />{draft.edited ? "查看编辑前案例的公开来源" : "在 OpenReview 查看论文与评审"}</a>}
        <p>核查依据本次提交的材料与检索所得来源。字符数量不说明材料完整性；请确认论文版本、正文、表格与附录是否齐全。长材料可能经过筛选，返回的证据不能证明所有内容均已覆盖。</p>
        <p>修订稿中的补充实验可能晚于原始审稿。回应审稿要求时，应同时核对版本与时间。</p>
      </section>
      <section className="transparency-section" aria-labelledby="privacy-receipt-title"><h3 id="privacy-receipt-title">上传与清理回执</h3><div className="transparency-receipt">
        {draft.upload ? <><strong>{draft.upload.metadataStripped ? "上传回执已确认 PDF 元数据清理" : "上传回执未确认元数据清理"}</strong><p>{draft.upload.fileName} · {draft.upload.pageCount} 页</p></> : <p>当前材料未关联 PDF 上传回执，不能据此确认 PDF 元数据清理。</p>}
        {activeNotice?.kind === "success" ? <div className="transparency-cleanup" role="status"><strong>{demo ? "演示会话已清除" : "后端已确认临时文件清理"}</strong><p>回执删除文件数：{activeNotice.response.purged_files_count}</p><p>{activeNotice.response.message}</p></div> : activeNotice?.kind === "error" ? <div className="transparency-cleanup" role="alert"><strong>清理尚未确认</strong><p>{activeNotice.message}</p></div> : <p>暂无本页会话清理成功回执。可返回工作台，在伦理报告中清理临时文件。</p>}
        <p>临时文件清理不等于删除历史审计记录或服务端备份。元数据脱敏也不保证正文不含身份信息。</p>
      </div></section>
    </div>

    <section className="transparency-section" aria-labelledby="guardrail-receipts-title"><h3 id="guardrail-receipts-title"><ShieldCheck size={19} aria-hidden="true" />本次伦理措施报告</h3><p className="field-hint">护栏开关表示请求设置，执行情况以返回报告为准。没有报告时，不标记为已验证。</p>
      {!report ? <p className="transparency-empty">完成核查后，在这里查看本次护栏报告。上传与清理回执单独展示。</p> : <div className="transparency-guards">
        <article><h4>双向中立取证</h4><p>{disabled("enable_bidirectional_neutrality") || (report.neutrality.bidirectional_search_executed ? "报告已执行双向检索。" : "报告未确认执行双向检索。")}</p><p>{report.neutrality.summary}</p></article>
        <article><h4>去名气公平重排</h4><p>{disabled("enable_fairness_rerank") || (report.fairness.applied ? `报告已执行重排，${report.fairness.rank_changes_count} 项名次变化。` : "报告未确认执行公平重排。")}</p><p>{report.fairness.explanation}</p></article>
        <article><h4>隐私与匿名</h4><p>{disabled("enable_privacy_sanitization") || (report.privacy.passed ? "报告隐私检查通过。" : "报告隐私检查待核验。")}</p><p>文本脱敏 {report.privacy.redacted_items_count} 项；身份推断{report.privacy.deanonymization_blocked ? "报告已拦截" : "未报告拦截"}。PDF 文件清理情况以独立上传回执为准。</p></article>
        <article><h4>文档指令隔离</h4><p>{disabled("enable_prompt_injection_shield") || (shield!.action_taken === "blocked" ? "报告已阻断文档指令。" : shield!.action_taken === "sanitized_and_isolated" ? "报告已隔离净化文档指令。" : shield!.detected ? "报告检测到风险，但未确认隔离或阻断。" : "报告未检测到注入；这不代表不存在其他攻击。")}</p></article>
        <article><h4>原文定位</h4><p>{disabled("enable_strict_evidence_anchor") || `引擎报告已定位 ${report.explainability_verified_anchors} 个锚点，${report.ungrounded_claims_downgraded} 项判断被降级或保留。`}</p><p>请逐项核对摘录、上下文与证据方向，定位成功不替代语义判断。</p></article>
        <article><h4>人工复核留痕</h4><p>{disabled("enable_human_review_gate") || (report.requires_human_review ? "报告要求人工复核。" : "报告未触发强制复核，结论仍需人工核对。")}</p><p>{reviewStatusLabels[result!.human_review_status]}。{report.human_review_reason}</p></article>
      </div>}
    </section>

    <section className="transparency-boundaries" aria-labelledby="transparency-boundaries-title"><h3 id="transparency-boundaries-title"><CircleHelp size={19} aria-hidden="true" />使用边界</h3><ul><li>系统提供辅助核查与回复建议，不作学术不端认定，也不替代作者、审稿人或领域专家的判断。</li><li>外部检索可能遗漏材料；模型也可能误判。案例展示只说明该次运行，不能推导总体准确率、召回率或节时比例。</li><li>真实模式会将核查所需文本发送至配置的模型服务。上传前请确认材料处理权限，避免提交未经授权的未公开信息。</li><li>请求模式记录本页提交的选择；实际运行参数和 token 用量未随结果返回，本页不将默认配置或估算值展示为本次实测数据。</li></ul>{report?.assistant_disclaimer && <p>{report.assistant_disclaimer}</p>}</section>
  </section>;
}
