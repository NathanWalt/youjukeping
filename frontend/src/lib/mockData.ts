import type { AuditRequest, AuditResult, PresetCaseDetail, PresetCaseSummary } from "./contracts";
import fixture from "./fixtures/demo.json";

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
    result.ethics_report.injection_shield = { detected: false, risk_level: "none", matched_patterns: [], sanitized_snippets: [], action_taken: "passed" };
    result.verdicts[0].original_statement = request.dispute_type === "citation_dispute" ? request.review_text ?? "" : request.paper_text ?? "";
    result.verdicts[0].source = request.dispute_type === "citation_dispute" ? "reviewer_claim" : "paper_claim";
    result.verdicts[0].dispute_type = request.dispute_type === "citation_dispute" ? "citation_dispute" : "missing_baseline";
    result.verdicts[0].reasoning = "当前仅回放离线流程，未分析编辑后的材料或执行所选护栏，不能据此作出学术判断。";
  }
  return result;
}

export function caseSummary(detail: PresetCaseDetail): PresetCaseSummary {
  return {
    case_id: detail.case_id, title: detail.title, scenario_tag: detail.scenario_tag,
    venue: detail.venue, submission_cutoff_date: detail.submission_cutoff_date,
    brief_description: detail.brief_description, highlight_ethics_feature: detail.highlight_ethics_feature,
  };
}
