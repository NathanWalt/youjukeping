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
    char_span: anchor.char_span as [number, number],
  })),
})) as AuditResult[];

export function caseToAuditRequest(detail: PresetCaseDetail): AuditRequest {
  // Explicit allowlist: never spread ac_reference_note into a model request.
  return {
    case_id: detail.case_id,
    paper_title: detail.title,
    paper_text: detail.paper_excerpt,
    review_text: detail.review_excerpt,
    submission_cutoff_date: detail.submission_cutoff_date,
    dispute_type: detail.scenario_tag === "citation_dispute" ? "citation_dispute" : "missing_baseline",
  };
}

export function caseSummary(detail: PresetCaseDetail): PresetCaseSummary {
  return {
    case_id: detail.case_id, title: detail.title, scenario_tag: detail.scenario_tag,
    venue: detail.venue, submission_cutoff_date: detail.submission_cutoff_date,
    brief_description: detail.brief_description, highlight_ethics_feature: detail.highlight_ethics_feature,
  };
}
