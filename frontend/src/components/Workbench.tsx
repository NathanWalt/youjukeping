"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { BookOpenCheck, Check, CircleHelp, FileSearch, FlaskConical, LoaderCircle, LockKeyhole, Network, Play, RefreshCw, ShieldCheck, Square, Unplug, X } from "lucide-react";
import { configuredMode, createApiClient, type ApiMode, type HealthResponse } from "../lib/api";
import type { AuditResult, PresetCaseDetail, PresetCaseSummary, SSEProgressEvent } from "../lib/contracts";
import { caseToAuditRequest } from "../lib/mockData";

type Connection = "loading" | "ready" | "unavailable";
const scenarioLabels = { missing_baseline: "基线核查", citation_dispute: "引用争议", prompt_injection_test: "安全测试" };

export default function Workbench() {
  const [mode, setMode] = useState<ApiMode>(configuredMode);
  const api = useMemo(() => createApiClient({ mode }), [mode]);
  const [view, setView] = useState<"workbench" | "benchmark">("workbench");
  const [connection, setConnection] = useState<Connection>("loading");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [cases, setCases] = useState<PresetCaseSummary[]>([]);
  const [selected, setSelected] = useState("");
  const [detail, setDetail] = useState<PresetCaseDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [progress, setProgress] = useState<SSEProgressEvent | null>(null);
  const [result, setResult] = useState<AuditResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [cancelled, setCancelled] = useState(false);
  const auditController = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setConnection("loading"); setHealth(null); setCases([]); setSelected("");
    setError(null); setProgress(null); setResult(null); setCancelled(false);
    async function load() {
      try {
        const status = await api.fetchHealth(controller.signal);
        if (status.status !== "ok") throw new Error("后端健康检查未通过。");
        const items = await api.fetchPresetCases(controller.signal);
        if (!Array.isArray(items)) throw new Error("案例列表格式不正确。");
        if (controller.signal.aborted) return;
        setHealth(status); setCases(items); setSelected(items[0]?.case_id ?? ""); setConnection("ready");
      } catch (reason) {
        if (controller.signal.aborted) return;
        setConnection("unavailable"); setError(reason instanceof Error ? reason.message : "后端暂时不可用。");
      }
    }
    void load();
    return () => controller.abort();
  }, [api, attempt]);

  useEffect(() => {
    const controller = new AbortController();
    setDetail(null); setResult(null); setProgress(null); setCancelled(false);
    if (selected) {
      void api.fetchCaseDetail(selected, controller.signal).then(value => {
        if (!controller.signal.aborted) setDetail(value);
      }).catch(reason => {
        if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "案例加载失败。");
      });
    }
    return () => controller.abort();
  }, [selected, api]);

  useEffect(() => () => auditController.current?.abort(), []);

  async function runPreview() {
    if (!detail || busy) return;
    const controller = new AbortController();
    auditController.current = controller;
    setBusy(true); setCancelled(false); setError(null); setProgress(null); setResult(null);
    await api.streamAudit(caseToAuditRequest(detail),
      event => { if (!controller.signal.aborted) setProgress(event); },
      value => { if (!controller.signal.aborted) setResult(value); },
      reason => { if (!controller.signal.aborted) setError(reason.message); },
      controller.signal,
    );
    if (auditController.current === controller) { setBusy(false); auditController.current = null; }
  }

  function cancelPreview() {
    auditController.current?.abort(); setBusy(false); setCancelled(true);
  }

  const percent = result ? 100 : progress ? Math.round((progress.step_index - (progress.status === "running" ? 1 : 0)) / 6 * 100) : 0;
  const stateLabel = mode === "mock" ? "离线演示" : connection === "loading" ? "正在连接" : connection === "unavailable" ? "后端未连接" : health?.engine_mode === "real" ? "真实引擎已连接" : "后端样例引擎";

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main">跳转到主要内容</a>
      <header className="topbar">
        <a href="/" className="brand" aria-label="有据可评首页">
          <span className="brand-icon"><BookOpenCheck size={24} aria-hidden="true" /></span>
          <span><strong>有据可评</strong><span className="brand-en">YouJuKePing</span></span>
        </a>
        <nav aria-label="主要导航" className="navigation">
          <button className={view === "workbench" ? "nav-button active" : "nav-button"} aria-current={view === "workbench" ? "page" : undefined} onClick={() => setView("workbench")}><FileSearch size={18} aria-hidden="true" />核查工作台</button>
          <button className={view === "benchmark" ? "nav-button active" : "nav-button"} aria-current={view === "benchmark" ? "page" : undefined} onClick={() => setView("benchmark")}><FlaskConical size={18} aria-hidden="true" />AC 评测与透明度</button>
        </nav>
        <span className={`connection-badge ${mode === "mock" ? "demo" : connection}`} role="status">
          {connection === "loading" && mode === "real" ? <LoaderCircle size={15} className="spin" aria-hidden="true" /> : mode === "mock" ? <FlaskConical size={15} aria-hidden="true" /> : connection === "ready" ? <Network size={15} aria-hidden="true" /> : <Unplug size={15} aria-hidden="true" />}{stateLabel}
        </span>
      </header>

      <div className="disclaimer"><ShieldCheck size={17} aria-hidden="true" /><span>辅助核查，审慎判断。系统提供证据与分析，关键结论请结合原文人工复核。</span></div>
      <main id="main" className="main">
        <section className="page-intro">
          <div><span className="eyebrow">EVIDENCE BEFORE JUDGMENT</span><h1>{view === "workbench" ? <>让每一次科研评议，<br className="mobile-break" />都有据可查。</> : "让效果可衡量，让条件可核验。"}</h1><p>{view === "workbench" ? "从论文主张与审稿争议出发，核对时间、比较条件与原文依据。" : "公开评测方法、数据来源与指标定义，审慎理解系统的能力边界。"}</p></div>
          <div className="intro-label"><LockKeyhole size={18} aria-hidden="true" /><span>证据可溯源<br /><strong>判断有边界</strong></span></div>
        </section>

        <div className={`mode-notice ${mode === "mock" ? "demo-notice" : "real-notice"}`}>
          <div><strong>{mode === "mock" ? "当前为离线演示" : "当前使用后端服务"}</strong><p>{mode === "mock" ? "人工构造样例，仅预览交互；未调用模型或学术检索，未产生真实评测数据。" : "所有请求均发送至配置的后端。连接失败时不会自动切换为演示结果。"}</p></div>
          <button className="button secondary small" disabled={busy} onClick={() => { setError(null); setMode(mode === "mock" ? "real" : "mock"); }}>{mode === "mock" ? "连接真实后端" : "离线演示预览"}</button>
        </div>

        {error && <div className="error-banner" role="alert"><Unplug size={19} aria-hidden="true" /><div><strong>{connection === "unavailable" ? "暂时无法使用后端服务" : "请求未完成"}</strong><p>{error}</p></div><button className="icon-button" aria-label="关闭错误提示" onClick={() => setError(null)}><X size={18} /></button></div>}

        {view === "workbench" ? <>
          <div className="workspace-grid">
            <section className="panel source-panel" aria-labelledby="source-title">
              <div className="panel-header"><div><span className="eyebrow">RESEARCH MATERIALS</span><h2 id="source-title">从一个争议开始</h2></div><span className="subtle-tag">{mode === "mock" ? "演示案例" : "后端案例"}</span></div>
              <p className="panel-description">选择一个案例，预览材料和核查流程。</p>
              {connection === "loading" ? <div className="loading-state"><LoaderCircle className="spin" size={22} aria-hidden="true" /><span>正在连接并读取案例…</span></div> : connection === "unavailable" ? <div className="empty-state"><span className="empty-icon"><Unplug size={30} aria-hidden="true" /></span><h3>工作台已就绪，等待后端连接</h3><p>启动后端后重试，或选择离线演示预览界面。</p><button className="button secondary" onClick={() => setAttempt(value => value + 1)}><RefreshCw size={16} aria-hidden="true" />重新连接</button></div> : cases.length === 0 ? <div className="empty-state"><FileSearch size={30} aria-hidden="true" /><h3>暂无可用案例</h3><p>请由后端提供符合共享契约的公开案例。</p></div> : <>
                <div className="case-list" aria-label="选择预览案例">{cases.map(item => <button key={item.case_id} disabled={busy} aria-pressed={selected === item.case_id} className={`case-button ${selected === item.case_id ? "selected" : ""}`} onClick={() => { setSelected(item.case_id); setError(null); }}><span className="case-check">{selected === item.case_id ? <Check size={16} aria-hidden="true" /> : <FileSearch size={16} aria-hidden="true" />}</span><span className="case-copy"><span className="case-title">{item.title}</span><span className="case-description">{item.brief_description}</span></span><span className="scenario-tag">{scenarioLabels[item.scenario_tag]}</span></button>)}</div>
                {detail ? <div className="material-preview"><div className="preview-heading"><h3>材料预览</h3><span>{mode === "mock" ? "人工构造样例" : detail.venue}</span></div><label>论文片段</label><blockquote>{detail.paper_excerpt}</blockquote><label>审稿意见</label><blockquote>{detail.review_excerpt}</blockquote><div className="material-footer"><span>投稿截止日期</span><time dateTime={detail.submission_cutoff_date}>{detail.submission_cutoff_date}</time></div></div> : <p className="muted" role="status">正在读取案例材料…</p>}
              </>}
            </section>

            <aside className="side-column">
              <section className="panel run-panel" aria-labelledby="run-title"><span className="panel-icon"><FileSearch size={23} aria-hidden="true" /></span><span className="eyebrow">AUDIT PREVIEW</span><h2 id="run-title">先看证据，再形成判断</h2><p className="panel-description">核查将依次完成材料解析、主张提取、文献检索、条件比对、伦理审查与评议生成。</p><div className="run-controls"><button className="button primary" disabled={!detail || busy || connection !== "ready"} onClick={() => void runPreview()}>{busy ? <LoaderCircle size={18} className="spin" aria-hidden="true" /> : <Play size={18} aria-hidden="true" />}{mode === "mock" ? "预览示例流程" : "开始核查"}</button>{busy && <button className="button secondary" onClick={cancelPreview}><Square size={15} aria-hidden="true" />取消</button>}</div>
                <div className="progress-area" role="status" aria-live="polite"><div className="progress-label"><span>{cancelled ? "已取消，可重新开始" : result ? mode === "mock" ? "示例回放完成" : "已收到核查结果" : progress ? `${progress.step_index}/6 · ${progress.title}` : "等待开始"}</span><span>{percent}%</span></div><div className="progress-track" role="progressbar" aria-label="核查进度" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${percent}%` }} /></div>{progress && !cancelled && <p>{mode === "mock" ? "仅回放样例进度，不代表真实检索或模型执行。" : progress.detail}</p>}</div>
                {result && <div className="result-summary"><span className="result-label">{mode === "mock" ? "样例返回 · 待核验" : "核查结果摘要"}</span><p>{result.verdicts[0]?.reasoning ?? "当前没有可展示的争议判断。"}</p><small>模型：{result.model_name}</small></div>}
              </section>
              <section className="guardrail-note"><ShieldCheck size={22} aria-hidden="true" /><div><h3>六维伦理护栏</h3><p>中立取证 · 公平检索 · 隐私保护<br />原文溯源 · 安全可靠 · 人工复核</p><span>具体执行情况以核查返回的报告为准。</span></div></section>
            </aside>
          </div>
          <div className="scope-note"><CircleHelp size={17} aria-hidden="true" /><p>当前版本提供基础工作台与流程预览。PDF 上传、证据联动、可比性矩阵及人工复核操作将在后续步骤接入。</p></div>
        </> : <section className="panel benchmark-panel" aria-labelledby="benchmark-title">
          <div className="panel-header"><div><span className="eyebrow">BENCHMARK TRANSPARENCY</span><h2 id="benchmark-title">AC 参考判断评测</h2></div><FlaskConical size={25} aria-hidden="true" /></div>
          <div className="benchmark-empty"><FlaskConical size={35} aria-hidden="true" /><h3>评测看板待接入</h3><p>评测看板尚未开放。完成评测后，将在这里展示方法对比、测试条件与指标说明。</p></div>
        </section>}
      </main>
      <footer className="footer"><span>有据可评 · YouJuKePing</span><span>查文献 · 对条件 · 定位原文 · 审慎评议</span><span>工作台基础版 / 0.1</span></footer>
    </div>
  );
}
