"use client";

import { useEffect, useState } from "react";
import { Check, Circle, CircleAlert, LoaderCircle, Pause, X } from "lucide-react";
import { formatElapsed, type StageProgress, type StageStatus } from "../lib/auditProgress";

interface Props {
  stages: StageProgress[];
  startedAt: number | null;
  finishedAt: number | null;
  phase: "idle" | "running" | "completed" | "failed" | "cancelled";
  demo: boolean;
}
const statusLabels: Record<StageStatus, string> = { pending: "等待", running: "执行中", completed: "已完成", warning: "有警告", error: "失败", cancelled: "已取消", not_reported: "未报告" };
const phaseLabels = { idle: "等待开始", running: "核查进行中", completed: "流程已结束", failed: "流程未完成", cancelled: "流程已取消" };

export default function AuditProgressTimeline({ stages, startedAt, finishedAt, phase, demo }: Props) {
  const [now, setNow] = useState(0);
  useEffect(() => {
    if (phase !== "running") return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 200);
    return () => clearInterval(timer);
  }, [phase, startedAt]);
  const completed = stages.filter(stage => stage.finishedAt !== null && ["completed", "warning"].includes(stage.status)).length;
  const current = stages.find(stage => stage.startedAt !== null && stage.finishedAt === null);
  return <section className="audit-timeline" aria-labelledby="timeline-title">
    <div className="timeline-heading"><div><h2 id="timeline-title">六阶段核查进度</h2><span role="status">{phaseLabels[phase]}{current ? ` · ${current.title}` : ""}</span></div><div className="timeline-clock"><span>{completed}/6 阶段完成</span><span aria-live="off">{demo ? "回放耗时" : "本地耗时"} {startedAt === null ? "0.0 秒" : formatElapsed((finishedAt ?? now) - startedAt)}</span></div></div>
    <ol className="timeline-stages">{stages.map(stage => {
      const active = stage.startedAt !== null && stage.finishedAt === null;
      const Icon = stage.status === "completed" ? Check : stage.status === "warning" ? CircleAlert : stage.status === "error" ? X : stage.status === "cancelled" ? Pause : active ? LoaderCircle : Circle;
      return <li key={stage.stage} data-status={stage.status} aria-current={active ? "step" : undefined}>
        <span className="stage-icon"><Icon size={17} className={active && stage.status === "running" ? "spin" : undefined} aria-hidden="true" /></span>
        <div><h3>{stage.title}</h3><div className="stage-meta"><span>{statusLabels[stage.status]}</span>{stage.startedAt !== null && <span aria-live="off">{formatElapsed((stage.finishedAt ?? now) - stage.startedAt)}</span>}</div><p>{stage.detail || (stage.status === "not_reported" ? "服务端未报告该阶段。" : "等待处理")}</p></div>
      </li>;
    })}</ol>
    <p className="timeline-footnote">{demo ? "人工样例回放，不代表真实检索或模型性能。" : "耗时按浏览器接收进度计时，包含网络等待。"}</p>
  </section>;
}
