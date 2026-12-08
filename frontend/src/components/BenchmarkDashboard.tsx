"use client";

import { useEffect, useId, useState } from "react";
import { CircleHelp, FlaskConical, LoaderCircle, RefreshCw, ShieldCheck } from "lucide-react";
import type { createApiClient } from "../lib/api";
import type { BenchmarkSummary } from "../lib/contracts";
import { benchmarkMethods, benchmarkMetrics, metricDisplay, offlineBenchmark, seconds, validReferenceCount } from "../lib/benchmark";

type BenchmarkApi = Pick<ReturnType<typeof createApiClient>, "mode" | "fetchBenchmarkSummary">;

export function BenchmarkReport({ summary, demo }: { summary: BenchmarkSummary; demo: boolean }) {
  const id = useId();
  const conditions = summary.conditions;
  const offline = demo || offlineBenchmark(summary);
  const references = validReferenceCount(summary);
  const missingDefinitions = benchmarkMetrics.some(metric => !conditions.metric_definitions[metric.key]?.trim());
  const extraDefinitions = Object.entries(conditions.metric_definitions).filter(([key]) => !benchmarkMetrics.some(metric => metric.key === key));
  return <div className="benchmark-report">
    <section className="benchmark-conditions" aria-labelledby={`${id}-conditions`}>
      <div className="benchmark-section-heading"><h3 id={`${id}-conditions`}>测试条件与输入隔离</h3><span className="benchmark-origin">{offline ? "离线回归 · 未运行模型" : "后端返回的评测摘要"}</span></div>
      {offline && <p className="benchmark-disclosure" role="note">{demo ? "当前展示 Step 7 离线回归摘要的静态快照。" : "后端返回的是离线适配器结果。"}未执行真实模型或检索，数值仅用于验证评测流程，不能作为 Agent 效果提升证据。</p>}
      <div className="benchmark-condition-grid">
        <dl className="benchmark-meta"><div><dt>数据来源</dt><dd>{conditions.dataset_source || "摘要未提供来源"}</dd></div><div><dt>基座模型 / 配置版本</dt><dd className="benchmark-model">{conditions.base_model_name || "未提供"}</dd></div><div><dt>评测时间</dt><dd><time dateTime={conditions.evaluated_at}>{new Date(conditions.evaluated_at).toLocaleString("zh-CN", { timeZone: "UTC", hour12: false })} UTC</time></dd></div></dl>
        <dl className="benchmark-counts"><div><dt>测试论文</dt><dd>{conditions.evaluated_papers_count}<span>篇</span></dd></div><div><dt>输入争议</dt><dd>{conditions.evaluated_disputes_count}<span>条</span></dd></div><div><dt>有效参考争议</dt><dd>{references}<span>条</span></dd></div><div><dt>模糊 / 未标注参考</dt><dd>{conditions.excluded_ambiguous_count}<span>条，排除一致率分母</span></dd></div></dl>
      </div>
      <div className="benchmark-isolation"><ShieldCheck size={19} aria-hidden="true" /><div><strong>报告中的 AC 输入隔离声明</strong><p>{conditions.ac_input_leakage_check || "摘要未提供隔离声明，请核验后解读结果。"}</p><small>页面原样展示报告声明；不据此证明预训练数据无污染或进程级数据隔离。</small></div></div>
    </section>

    {summary.methods.length > 0 && conditions.evaluated_disputes_count > 0 ? <>
      <div className="benchmark-comparison-heading"><div><span className="eyebrow">SAME BASE MODEL · TWO METHODS</span><h3>方法对比{offline ? " · 离线流程示例" : ""}</h3><p>百分比使用统一 0–100% 尺度；耗时单独比较，不计算综合分数。</p></div><span className="subtle-tag">{summary.methods.length}/2 种方法返回</span></div>
      <ul className="benchmark-legend" aria-label="对比方法">{benchmarkMethods.map(item => {
        const method = summary.methods.find(value => value.method_id === item.id);
        return <li key={item.id} data-method={item.id}><span className="benchmark-swatch" aria-hidden="true" /><div><strong>{item.label} <span>{item.id === "vanilla_llm" ? "Vanilla LLM" : "Full Agent"}</span></strong><small>{method?.method_label || "摘要未返回该方法，指标不补零"}</small></div></li>;
      })}</ul>
      <p className="benchmark-denominator-note"><CircleHelp size={17} aria-hidden="true" /><span>一致率有 {references} 条有效参考。摘要未提供引文、攻击及证据不足样本的分母；这些指标中的零值标为 <strong>0 / N/A</strong>，暂不能区分实际为零和无样本占位。逐条分母及样本分组须核对原始评测记录。</span></p>
      <div className="benchmark-chart-grid">{benchmarkMetrics.map(metric => {
        const latency = metric.key === "avg_latency_sec";
        const chartVisible = !(offline && latency);
        const maxLatency = Math.max(...summary.methods.map(method => method.avg_latency_sec));
        return <figure className="benchmark-metric-card" data-metric={metric.key} key={metric.key} aria-labelledby={`${id}-${metric.key}`}>
          <figcaption><h3 id={`${id}-${metric.key}`}>{latency && offline ? "离线适配器耗时" : metric.label}</h3><p>{latency && offline ? "仅记录本地适配器执行时间，不比较模型速度。" : metric.note}</p></figcaption>
          {benchmarkMethods.map(item => {
            const method = summary.methods.find(value => value.method_id === item.id);
            const value = metricDisplay(summary, method, metric.key);
            return <div className="benchmark-bar-row" data-method={item.id} key={item.id}><span className="benchmark-short-name">{item.short}</span>{chartVisible && <span className="benchmark-bar-track" aria-hidden="true" data-unavailable={value.width === null}>{value.width !== null && <span className="benchmark-bar-fill" style={{ width: `${value.width}%` }} />}</span>}<strong className="benchmark-value">{value.text}</strong></div>;
          })}
          {chartVisible && <div className="benchmark-chart-axis" aria-hidden="true"><span>{latency ? "0 秒" : "0%"}</span><span>{latency ? seconds(maxLatency) : "100%"}</span></div>}
          <a className="benchmark-definition-link" href={`#${id}-definition-${metric.key}`}>查看指标定义</a>
        </figure>;
      })}</div>
    </> : <div className="benchmark-empty"><FlaskConical size={30} aria-hidden="true" /><h3>尚无可比较的评测结果</h3><p>摘要没有可比较的样本或方法数据，保留测试条件与指标说明，不展示效果数值。</p></div>}

    <section className="benchmark-definitions" aria-labelledby={`${id}-definitions`}><h3 id={`${id}-definitions`}>指标定义与计算边界</h3>
      {missingDefinitions && <p className="benchmark-disclosure">部分指标定义未随摘要返回，请补齐报告后再解读对应数值。</p>}
      <dl>{benchmarkMetrics.map(metric => <div id={`${id}-definition-${metric.key}`} tabIndex={-1} key={metric.key}><dt>{metric.label}<code>{metric.key}</code></dt><dd>{conditions.metric_definitions[metric.key] || "摘要未提供此指标的计算定义。"}</dd></div>)}{extraDefinitions.map(([key, definition]) => <div key={key}><dt>{key}</dt><dd>{definition}</dd></div>)}</dl>
    </section>
    <section className="benchmark-limitations" aria-labelledby={`${id}-limitations`}><h3 id={`${id}-limitations`}>局限性与结果解读</h3><p>{summary.limitations_note || "摘要未披露局限性，请补充测试条件后解读。"}</p><p className="benchmark-fixed-caveat">AC 意见是参考判断，不是绝对真值；小样本、修改样例或混合统计不代表真实科研场景的总体效果。当前摘要未包含分组分母、失败数或模型服务端完整版本，详情以原始评测记录为准。</p></section>
  </div>;
}

export default function BenchmarkDashboard({ api }: { api: BenchmarkApi }) {
  const [summary, setSummary] = useState<BenchmarkSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setSummary(null); setError(null); setLoading(true);
    void api.fetchBenchmarkSummary(controller.signal).then(value => {
      if (!controller.signal.aborted) setSummary(value);
    }).catch(reason => {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "评测摘要读取失败。");
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [api, attempt]);

  return <section className="panel benchmark-panel" aria-labelledby="benchmark-title" aria-busy={loading}>
    <div className="panel-header"><div><span className="eyebrow">BENCHMARK TRANSPARENCY</span><h2 id="benchmark-title">AC 评测基准与实验透明度</h2></div><button className="button secondary small benchmark-refresh" disabled={loading} onClick={() => setAttempt(value => value + 1)}><RefreshCw size={16} aria-hidden="true" />刷新评测摘要</button></div>
    <p className="panel-description">先核对数据来源、样本量和模型条件，再阅读方法对比。刷新只读取已有报告，不启动模型评测。</p>
    {loading ? <div className="loading-state" role="status"><LoaderCircle size={22} className="spin" aria-hidden="true" />正在读取评测摘要…</div> : error ? <div className="benchmark-load-error" role="alert"><h3>评测摘要暂不可用</h3><p>{error}</p><p>请检查后端和报告后刷新；真实请求失败不会自动显示离线样例。</p></div> : summary && <BenchmarkReport summary={summary} demo={api.mode === "mock"} />}
  </section>;
}
