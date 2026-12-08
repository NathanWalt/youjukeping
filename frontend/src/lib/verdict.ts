import type { CandidatePaperComparison, ComparabilityDimension, ComparabilityStatus, VerdictLabel } from "./contracts";

export const verdictLabels: Record<VerdictLabel, { label: string; english: string; tone: string }> = {
  supported: { label: "结论有据", english: "Supported", tone: "supported" },
  unsubstantiated: { label: "缺少依据", english: "Unsubstantiated", tone: "unsubstantiated" },
  partially_supported: { label: "部分成立", english: "Partially Supported", tone: "partial" },
  abstained_insufficient_evidence: { label: "证据不足 · 弃答", english: "Abstained", tone: "abstained" },
};
export const comparabilityLabels: Record<ComparabilityStatus, string> = {
  comparable: "可比", partially_comparable: "部分可比", incomparable: "不可比", insufficient_info: "信息不足",
};
const dimensions: { dimension: ComparabilityDimension["dimension"]; label: string }[] = [
  { dimension: "publication_window", label: "发表时间窗口" },
  { dimension: "task_alignment", label: "研究任务" },
  { dimension: "dataset_and_metric", label: "数据集与指标" },
  { dimension: "compute_and_protocol", label: "资源与实验协议" },
];

export function comparisonRows(paper: CandidatePaperComparison, citationDispute: boolean): ComparabilityDimension[] {
  const definitions = [...dimensions];
  if (citationDispute || paper.dimensions.some(item => item.dimension === "substantive_relevance")) {
    definitions.push({ dimension: "substantive_relevance", label: "引用实质关联" });
  }
  return definitions.map(definition => paper.dimensions.find(item => item.dimension === definition.dimension) ?? {
    ...definition, status: "insufficient_info", summary: "未返回该维度的核查信息。", evidence_anchor_ids: [],
  });
}

export function confidencePercent(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1 ? Math.round(value * 100) : null;
}
