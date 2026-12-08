"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { BookOpenCheck, CircleHelp, FileSearch, FlaskConical, LoaderCircle, LockKeyhole, Network, Play, ShieldCheck, Square, Unplug, X } from "lucide-react";
import { configuredMode, createApiClient, type ApiMode, type HealthResponse } from "../lib/api";
import type { AuditResult, PresetCaseSummary, SSEProgressEvent } from "../lib/contracts";
import { buildAuditRequest, draftFromCase, editDraft, emptyDraft, validateDraft, type DraftFields, type InputSource } from "../lib/auditInput";
import AuditInputPanel from "./AuditInputPanel";

type Connection = "loading" | "ready" | "unavailable";
const disputeLabels = { comprehensive: "综合核查", missing_baseline: "仅查遗漏基线", citation_dispute: "仅查引用争议" };

export default function Workbench() {
  const [mode, setMode] = useState<ApiMode>(configuredMode);
  const api = useMemo(() => createApiClient({ mode }), [mode]);
  const [view, setView] = useState<"workbench" | "benchmark">("workbench");
  const [connection, setConnection] = useState<Connection>("loading");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [cases, setCases] = useState<PresetCaseSummary[]>([]);
  const [draft, setDraft] = useState(() => emptyDraft());
  const [pending, setPending] = useState<"case" | "upload" | null>(null);
  const [inputError, setInputError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [progress, setProgress] = useState<SSEProgressEvent | null>(null);
  const [result, setResult] = useState<AuditResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [cancelled, setCancelled] = useState(false);
  const auditController = useRef<AbortController | null>(null);
  const inputController = useRef<AbortController | null>(null);

  function clearResult() { setProgress(null); setResult(null); setCancelled(false); setError(null); }

  useEffect(() => {
    const controller = new AbortController();
    inputController.current = controller;
    setConnection("loading"); setHealth(null); setCases([]); setDraft(emptyDraft()); setPending(null);
    setInputError(null); setError(null); setProgress(null); setResult(null); setCancelled(false);
    async function load() {
      try {
        const status = await api.fetchHealth(controller.signal);
        if (status.status !== "ok") throw new Error("后端健康检查未通过。");
        if (controller.signal.aborted) return;
        setHealth(status); setConnection("ready"); setPending("case");
        try {
          const items = await api.fetchPresetCases(controller.signal);
          if (!Array.isArray(items)) throw new Error("案例列表格式不正确。");
          if (controller.signal.aborted) return;
          setCases(items);
          if (items[0]) {
            const detail = await api.fetchCaseDetail(items[0].case_id, controller.signal);
            if (!controller.signal.aborted) setDraft(draftFromCase(detail));
          }
        } catch (reason) {
          if (!controller.signal.aborted) setInputError(reason instanceof Error ? reason.message : "案例读取失败，可以改用上传 / 粘贴。");
        }
      } catch (reason) {
        if (!controller.signal.aborted) {
          setConnection("unavailable"); setError(reason instanceof Error ? reason.message : "后端暂时不可用。");
        }
      } finally {
        if (inputController.current === controller) { setPending(null); inputController.current = null; }
      }
    }
    void load();
    return () => controller.abort();
  }, [api, attempt]);

  useEffect(() => () => { auditController.current?.abort(); inputController.current?.abort(); }, []);

  async function selectCase(caseId: string) {
    if (busy || pending) return;
    const controller = new AbortController();
    inputController.current?.abort(); inputController.current = controller;
    setPending("case"); setInputError(null); clearResult();
    try {
      const detail = await api.fetchCaseDetail(caseId, controller.signal);
      if (!controller.signal.aborted) setDraft(previous => draftFromCase(detail, previous.ethicsConfig));
    } catch (reason) {
      if (!controller.signal.aborted) setInputError(reason instanceof Error ? reason.message : "案例加载失败。");
    } finally {
      if (inputController.current === controller) { setPending(null); inputController.current = null; }
    }
  }

  function changeSource(source: InputSource) {
    if (busy || pending || source === draft.source) return;
    setDraft(emptyDraft(source, draft.ethicsConfig)); setInputError(null); clearResult();
    if (source === "preset" && cases[0]) void selectCase(cases[0].case_id);
  }

  function changeDraft(patch: Partial<DraftFields>) {
    setDraft(previous => editDraft(previous, patch)); setInputError(null); clearResult();
  }

  async function uploadPdf(file: File) {
    if (busy || pending) return;
    if (mode === "real" && connection !== "ready") { setInputError("请先连接后端后上传 PDF，也可以直接粘贴正文。"); return; }
    const controller = new AbortController();
    inputController.current?.abort(); inputController.current = controller;
    setPending("upload"); setInputError(null); clearResult();
    try {
      const document = await api.uploadSessionPdf(file, draft.reviewText, controller.signal);
      if (!controller.signal.aborted) setDraft(previous => ({
        ...previous, source: "custom", presetId: null, edited: false,
        paperTitle: document.paper_title, paperText: document.extracted_text,
        upload: { sessionId: document.session_id, fileName: file.name, pageCount: document.page_count, metadataStripped: document.metadata_stripped },
      }));
    } catch (reason) {
      if (!controller.signal.aborted) setInputError(reason instanceof Error ? reason.message : "上传失败，请重试。");
    } finally {
      if (inputController.current === controller) { setPending(null); inputController.current = null; }
    }
  }

  function cancelInput() {
    inputController.current?.abort(); inputController.current = null;
    setPending(null); setInputError("操作已取消，原有材料保持不变。");
  }

  function clearPaper() {
    setDraft(previous => ({ ...previous, paperTitle: "", paperText: "", presetId: null, edited: false, upload: null }));
    setInputError(null); clearResult();
  }

  async function runPreview() {
    if (busy || pending || connection !== "ready") return;
    const issues = validateDraft(draft);
    if (issues.length) { setError(issues[0]); return; }
    const controller = new AbortController();
    auditController.current = controller;
    const request = buildAuditRequest(draft);
    setBusy(true); clearResult();
    await api.streamAudit(request,
      event => { if (!controller.signal.aborted) setProgress(event); },
      value => { if (!controller.signal.aborted) setResult(value); },
      reason => { if (!controller.signal.aborted) setError(reason.message); },
      controller.signal,
    );
    if (auditController.current === controller) { setBusy(false); auditController.current = null; }
  }

  function cancelPreview() { auditController.current?.abort(); setBusy(false); setCancelled(true); }

  const issues = validateDraft(draft);
  const enabledGuards = Object.values(draft.ethicsConfig).filter(Boolean).length;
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
          <button className="button secondary small" disabled={busy || pending !== null} onClick={() => { setError(null); setMode(mode === "mock" ? "real" : "mock"); }}>{mode === "mock" ? "连接真实后端" : "离线演示预览"}</button>
        </div>

        {error && <div className="error-banner" role="alert"><Unplug size={19} aria-hidden="true" /><div><strong>{connection === "unavailable" ? "暂时无法使用后端服务" : "请求未完成"}</strong><p>{error}</p></div><button className="icon-button" aria-label="关闭错误提示" onClick={() => setError(null)}><X size={18} /></button></div>}

        {view === "workbench" ? <>
          <div className="workspace-grid">
            <AuditInputPanel
              draft={draft} cases={cases} demo={mode === "mock"} connected={connection === "ready"}
              loading={connection === "loading"} busy={busy} pending={pending} inputError={inputError}
              onSourceChange={changeSource} onCaseSelect={caseId => void selectCase(caseId)} onChange={changeDraft}
              onUpload={file => void uploadPdf(file)} onClearPaper={clearPaper} onCancelInput={cancelInput}
              onInputError={setInputError} onReconnect={() => setAttempt(value => value + 1)}
            />

            <aside className="side-column">
              <section className="panel run-panel" aria-labelledby="run-title"><span className="panel-icon"><FileSearch size={23} aria-hidden="true" /></span><span className="eyebrow">AUDIT PREVIEW</span><h2 id="run-title">先看证据，再形成判断</h2><p className="panel-description">核查将依次完成材料解析、主张提取、文献检索、条件比对、伦理审查与评议生成。</p><dl className="run-settings"><div><dt>核查模式</dt><dd>{disputeLabels[draft.disputeType]}</dd></div><div><dt>投稿截止日</dt><dd>{draft.cutoffDate || "待选择"}</dd></div><div><dt>伦理护栏</dt><dd>{enabledGuards}/6 已开启</dd></div></dl>{issues.length > 0 && <p className="field-hint">{issues[0]}</p>}{mode === "mock" && <p className="field-hint">当前仅回放流程，材料编辑与开关不会触发真实模型或护栏。</p>}<div className="run-controls"><button className="button primary" disabled={issues.length > 0 || busy || pending !== null || connection !== "ready"} onClick={() => void runPreview()}>{busy ? <LoaderCircle size={18} className="spin" aria-hidden="true" /> : <Play size={18} aria-hidden="true" />}{mode === "mock" ? "预览示例流程" : "开始核查"}</button>{busy && <button className="button secondary" onClick={cancelPreview}><Square size={15} aria-hidden="true" />取消</button>}</div>
                <div className="progress-area" role="status" aria-live="polite"><div className="progress-label"><span>{cancelled ? "已取消，可重新开始" : result ? mode === "mock" ? "示例回放完成" : "已收到核查结果" : progress ? `${progress.step_index}/6 · ${progress.title}` : "等待开始"}</span><span>{percent}%</span></div><div className="progress-track" role="progressbar" aria-label="核查进度" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${percent}%` }} /></div>{progress && !cancelled && <p>{mode === "mock" ? "仅回放样例进度，不代表真实检索或模型执行。" : progress.detail}</p>}</div>
                {result && <div className="result-summary"><span className="result-label">{mode === "mock" ? "样例返回 · 待核验" : "核查结果摘要"}</span><p>{result.verdicts[0]?.reasoning ?? "当前没有可展示的争议判断。"}</p><small>模型：{result.model_name}</small></div>}
              </section>
              <section className="guardrail-note"><ShieldCheck size={22} aria-hidden="true" /><div><h3>六维伦理护栏</h3><p>中立取证 · 公平检索 · 隐私保护<br />原文溯源 · 安全可靠 · 人工复核</p><span>具体执行情况以核查返回的报告为准。</span></div></section>
            </aside>
          </div>
          <div className="scope-note"><CircleHelp size={17} aria-hidden="true" /><p>上传或编辑材料后，请核对截止日期与核查范围；核查结论仍需结合原文人工确认。</p></div>
        </> : <section className="panel benchmark-panel" aria-labelledby="benchmark-title">
          <div className="panel-header"><div><span className="eyebrow">BENCHMARK TRANSPARENCY</span><h2 id="benchmark-title">AC 参考判断评测</h2></div><FlaskConical size={25} aria-hidden="true" /></div>
          <div className="benchmark-empty"><FlaskConical size={35} aria-hidden="true" /><h3>评测看板待接入</h3><p>评测看板尚未开放。完成评测后，将在这里展示方法对比、测试条件与指标说明。</p></div>
        </section>}
      </main>
      <footer className="footer"><span>有据可评 · YouJuKePing</span><span>查文献 · 对条件 · 定位原文 · 审慎评议</span><span>核查工作台 / 0.2</span></footer>
    </div>
  );
}
