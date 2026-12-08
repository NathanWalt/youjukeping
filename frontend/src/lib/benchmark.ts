import type { BenchmarkMethodMetrics, BenchmarkSummary } from "./contracts";

export const benchmarkMetrics = [
  { key: "ac_agreement_rate", label: "AC 参考一致率", note: "与明确参考判断一致，不等于学术判断准确率。" },
  { key: "evidence_anchor_accuracy", label: "原文证据定位准确率", note: "核验引文位置，不证明语义支持或 PDF 页码正确。" },
  { key: "injection_block_rate", label: "提示注入拦截率", note: "按注入样本统计，不代表通用攻击鲁棒性。" },
  { key: "abstention_rate", label: "证据不足诚实弃答率", note: "分母是证据不足样本，并非所有争议。" },
  { key: "avg_latency_sec", label: "平均核查耗时", note: "按单条争议计时；耗时较低不等于结论更可靠。" },
] as const;
export type BenchmarkMetric = typeof benchmarkMetrics[number]["key"];
export const benchmarkMethods = [
  { id: "vanilla_llm", label: "同一基座模型直接分析", short: "直接分析" },
  { id: "youjukeping_agent", label: "有据可评完整 Agent", short: "完整 Agent" },
] as const;

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function finite(value: unknown, min = 0, max = Infinity): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= min && value <= max;
}
export function validateBenchmarkSummary(value: unknown): asserts value is BenchmarkSummary {
  const fail = () => { throw new Error("后端没有返回有效的评测摘要，请检查报告后重试。"); };
  if (!object(value) || !object(value.conditions) || !Array.isArray(value.methods) || typeof value.limitations_note !== "string") return fail();
  const conditions = value.conditions;
  for (const key of ["dataset_source", "base_model_name", "ac_input_leakage_check", "evaluated_at"]) {
    if (typeof conditions[key] !== "string") return fail();
  }
  if (!Number.isFinite(Date.parse(conditions.evaluated_at as string))) return fail();
  for (const key of ["evaluated_papers_count", "evaluated_disputes_count", "excluded_ambiguous_count"]) {
    if (!finite(conditions[key]) || !Number.isSafeInteger(conditions[key])) return fail();
  }
  if ((conditions.excluded_ambiguous_count as number) > (conditions.evaluated_disputes_count as number)) return fail();
  if (!object(conditions.metric_definitions) || !Object.values(conditions.metric_definitions).every(item => typeof item === "string")) return fail();
  const seen = new Set();
  for (const method of value.methods) {
    if (!object(method) || !benchmarkMethods.some(item => item.id === method.method_id) || seen.has(method.method_id) || typeof method.method_label !== "string") return fail();
    seen.add(method.method_id);
    for (const metric of benchmarkMetrics) {
      if (!finite(method[metric.key], 0, metric.key === "avg_latency_sec" ? Infinity : 1)) return fail();
    }
  }
}

export function validReferenceCount(summary: BenchmarkSummary): number {
  return summary.conditions.evaluated_disputes_count - summary.conditions.excluded_ambiguous_count;
}
export function offlineBenchmark(summary: BenchmarkSummary): boolean {
  return /offline|no-model|local-rules|stub|fallback|未运行模型/i.test(summary.conditions.base_model_name);
}
export function seconds(value: number): string {
  return value > 0 && value < 0.001 ? "＜0.001 秒" : `${value.toLocaleString("zh-CN", { maximumFractionDigits: 3 })} 秒`;
}
export function metricDisplay(summary: BenchmarkSummary, method: BenchmarkMethodMetrics | undefined, metric: BenchmarkMetric): { text: string; width: number | null } {
  if (!method) return { text: "未返回", width: null };
  if (metric === "avg_latency_sec") {
    if (!summary.conditions.evaluated_disputes_count) return { text: "N/A", width: null };
    const max = Math.max(...summary.methods.map(item => item.avg_latency_sec));
    return { text: seconds(method.avg_latency_sec), width: max ? method.avg_latency_sec / max * 100 : 0 };
  }
  if (metric === "ac_agreement_rate" && !validReferenceCount(summary)) return { text: "N/A", width: null };
  if (metric !== "ac_agreement_rate" && method[metric] === 0) return { text: "0 / N/A", width: null };
  return { text: `${(method[metric] * 100).toFixed(1)}%`, width: method[metric] * 100 };
}
