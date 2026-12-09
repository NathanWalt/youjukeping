"use client";

import { useId, useRef, useState } from "react";
import { CircleHelp, X } from "lucide-react";

const scenarios = [
  {
    title: "论文自查",
    materials: "上传论文 PDF 或粘贴正文，审稿意见可留空。",
    action: "选择“综合核查”；只关注对比实验时，选择“仅查遗漏基线”。",
    focus: "重点查看论文主张、比较范围与原文证据。",
  },
  {
    title: "辅助审稿",
    materials: "上传待评论文；已有具体疑点时，可填入审稿意见框。",
    action: "选择“综合核查”，检查实验比较、相关工作和证据依据。",
    focus: "用核查结果辅助组织评审意见，最终评价由你确认。",
  },
  {
    title: "核验已有审稿意见",
    materials: "提供论文，以及需要核验的原始审稿意见或具体要求。",
    action: "选择“综合核查”；仅检查补做基线要求时，选“仅查遗漏基线”。",
    focus: "核对要求的依据与实验条件，再参考建议准备回复。",
  },
  {
    title: "引用争议",
    materials: "提供论文和具体引用要求，建议写明被要求引用的文献。",
    action: "选择“仅查引用争议”，审稿意见或引用要求在此模式下必填。",
    focus: "核对文献的实质关联、公开时间及引用理由。",
  },
];

export default function UsageHelp() {
  const id = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);

  function show() {
    if (!dialog.current || dialog.current.open) return;
    dialog.current.showModal();
    setOpen(true);
    closeButton.current?.focus();
  }
  function close() {
    dialog.current?.close();
  }

  return <>
    <button ref={trigger} type="button" className="usage-help-button" aria-label="使用帮助" title="使用帮助" aria-haspopup="dialog" aria-controls={id} aria-expanded={open} onClick={show}><CircleHelp size={17} aria-hidden="true" /><span className="help-label">帮助</span></button>
    <dialog ref={dialog} id={id} className="usage-help-dialog" aria-labelledby={`${id}-title`} aria-describedby={`${id}-description`} onKeyDown={event => {
      if (event.key !== "Tab") return;
      const buttons = event.currentTarget.querySelectorAll<HTMLButtonElement>("button:not(:disabled)");
      const first = buttons[0]; const last = buttons[buttons.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    }} onClose={() => { setOpen(false); trigger.current?.focus(); }} onClick={event => {
      if (event.target !== event.currentTarget) return;
      const bounds = event.currentTarget.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) close();
    }}>
      <div className="usage-help-header"><div><span className="eyebrow">QUICK START</span><h2 id={`${id}-title`}>使用帮助</h2><p id={`${id}-description`}>按用途准备材料，选择适合的核查模式。</p></div><button ref={closeButton} type="button" className="usage-help-close" aria-label="关闭使用帮助" onClick={close}><X size={20} aria-hidden="true" /></button></div>
      <div className="usage-help-body">
        <p className="usage-help-answer"><strong>只有论文也可以核查。</strong>论文自查和辅助审稿不要求已有评审原文；要核验某条审稿要求时，再提供对应意见。</p>
        <div className="usage-help-scenarios">{scenarios.map(item => <section key={item.title}><h3>{item.title}</h3><dl><div><dt>准备</dt><dd>{item.materials}</dd></div><div><dt>操作</dt><dd>{item.action}</dd></div></dl><p>{item.focus}</p></section>)}</div>
        <section className="usage-help-common"><h3>通用操作</h3><p>上传 / 粘贴材料 → 确认核查模式与投稿截止日 → 选择速度并开始 → 点击证据核对原文 → 人工确认或纠错。</p><p><strong>标准核查</strong>按当前服务配置执行；<strong>快速核查</strong>关闭模型思考，保留检索、证据核验与伦理护栏。</p></section>
      </div>
      <div className="usage-help-footer"><span>重要结论请结合原文人工核验。</span><button type="button" className="button primary small" onClick={close}>知道了</button></div>
    </dialog>
  </>;
}
