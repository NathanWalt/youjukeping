import type { AuditRequest, AuditResult, BenchmarkSummary, PresetCaseDetail, PresetCaseSummary } from "./contracts";
import fixture from "./fixtures/demo.json";
import benchmarkFixture from "./fixtures/benchmark.json";

export const demoBenchmark = benchmarkFixture as BenchmarkSummary;

// Synthetic fixtures are for UI development only, never public ICLR evaluation data.
export const demoCases: PresetCaseDetail[] = fixture.cases as PresetCaseDetail[];
// JSON imports widen tuples to number[]; restore the shared tuple shape.
// tests/validate_fixtures.py checks the values and quote spans against Pydantic.
export const demoResults: AuditResult[] = fixture.results.map(result => ({
  ...result,
  evidence_anchors: result.evidence_anchors.map(anchor => ({
    ...anchor,
    char_span: anchor.char_span as [number, number] | null,
  })),
})) as AuditResult[];

export function createDemoResult(request: AuditRequest): AuditResult {
  const template = request.case_id ? demoResults.find(item => item.case_id === request.case_id) : demoResults[0];
  if (!template) throw new Error("未找到该离线演示案例。");
  const result = structuredClone(template);
  result.paper_title = request.paper_title?.trim() || result.paper_title;
  result.submission_cutoff_date = request.submission_cutoff_date ?? result.submission_cutoff_date;
  if (!request.case_id || (request.submission_cutoff_date && request.submission_cutoff_date !== template.submission_cutoff_date)) {
    result.case_id = null;
    result.status = "abstained";
    result.verdicts = [result.verdicts[0]];
    result.verdicts[0].verdict = "abstained_insufficient_evidence";
    result.verdicts[0].confidence = 0;
    result.verdicts[0].supporting_anchor_ids = [];
    result.verdicts[0].opposing_anchor_ids = [];
    result.verdicts[0].compared_papers = [];
    result.verdicts[0].recommendation = "请在真实后端中核验当前材料、日期窗口和公开文献，离线回放不形成实质建议。";
    result.ethics_report.ungrounded_claims_downgraded = 1;
    result.paper_title = request.paper_title?.trim() || "自定义材料（离线演示）";
    result.evidence_anchors = [];
    result.ethics_report.explainability_verified_anchors = 0;
    result.ethics_report.neutrality = { bidirectional_search_executed: false, supporting_evidence_count: 0, opposing_evidence_count: 0, neutral_tone_verified: false, summary: "自定义材料仅回放流程，未执行双向取证。" };
    result.ethics_report.fairness = { applied: false, rank_changes_count: 0, promoted_new_or_low_citation_count: 0, explanation: "未对自定义材料执行重排。" };
    result.ethics_report.privacy = { passed: false, deanonymization_blocked: false, redacted_items_count: 0, metadata_stripped: false, notes: ["未对自定义材料执行隐私扫描或 PDF 处理。"] };
    result.ethics_report.injection_shield = { detected: false, risk_level: "none", matched_patterns: [], sanitized_snippets: [], action_taken: "passed" };
    result.verdicts[0].original_statement = request.dispute_type === "citation_dispute" ? request.review_text ?? "" : request.paper_text ?? "";
    result.verdicts[0].source = request.dispute_type === "citation_dispute" ? "reviewer_claim" : "paper_claim";
    result.verdicts[0].dispute_type = request.dispute_type === "citation_dispute" ? "citation_dispute" : "missing_baseline";
    result.verdicts[0].reasoning = "当前仅回放离线流程，未分析编辑后的材料或执行所选护栏，不能据此作出学术判断。";
  }
  // Toggle changes below simulate report states only; no real guardrail is executed.
  const config = request.ethics_config;
  if (config?.enable_bidirectional_neutrality === false) result.ethics_report.neutrality = { bidirectional_search_executed: false, supporting_evidence_count: 0, opposing_evidence_count: 0, neutral_tone_verified: false, summary: "示例中未启用双向中立取证。" };
  if (config?.enable_fairness_rerank === false) {
    result.ethics_report.fairness = { applied: false, rank_changes_count: 0, promoted_new_or_low_citation_count: 0, explanation: "示例中关闭公平重排，保持默认名次。" };
    for (const verdict of result.verdicts) for (const paper of verdict.compared_papers) paper.fairness_reranked_rank = paper.original_rank;
  }
  if (config?.enable_privacy_sanitization === false) result.ethics_report.privacy = { passed: false, deanonymization_blocked: false, redacted_items_count: 0, metadata_stripped: false, notes: ["示例中未启用隐私脱敏。"] };
  if (config?.enable_prompt_injection_shield === false) result.ethics_report.injection_shield = { detected: false, risk_level: "none", matched_patterns: [], sanitized_snippets: [], action_taken: "passed" };
  if (config?.enable_strict_evidence_anchor === false) { result.ethics_report.explainability_verified_anchors = 0; result.ethics_report.ungrounded_claims_downgraded = 0; }
  if (config?.enable_human_review_gate === false) { result.ethics_report.requires_human_review = false; result.ethics_report.human_review_reason = "示例中未启用强制人工复核；仍需人工核对学术结论。"; }
  return result;
}

export function caseSummary(detail: PresetCaseDetail): PresetCaseSummary {
  return {
    case_id: detail.case_id, title: detail.title, scenario_tag: detail.scenario_tag,
    venue: detail.venue, submission_cutoff_date: detail.submission_cutoff_date,
    brief_description: detail.brief_description, highlight_ethics_feature: detail.highlight_ethics_feature,
  };
}
