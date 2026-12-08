"""Validate UI fixtures against the frozen Python contracts without network access."""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from contracts.schemas import AuditResult, BenchmarkSummary, PresetCaseDetail

fixture_path = Path(__file__).resolve().parents[1] / "src/lib/fixtures/demo.json"
fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
cases = {item["case_id"]: PresetCaseDetail.model_validate(item) for item in fixture["cases"]}
for item in fixture["results"]:
    result = AuditResult.model_validate(item)
    case = cases[result.case_id]
    anchors = {anchor.anchor_id for anchor in result.evidence_anchors}
    assert len(anchors) == len(result.evidence_anchors)
    for verdict in result.verdicts:
        assert set(verdict.supporting_anchor_ids + verdict.opposing_anchor_ids) <= anchors
        assert not set(verdict.supporting_anchor_ids) & set(verdict.opposing_anchor_ids)
        for paper in verdict.compared_papers:
            dimensions = [dimension.dimension for dimension in paper.dimensions]
            assert len(set(dimensions)) == len(dimensions)
            assert {"publication_window", "task_alignment", "dataset_and_metric", "compute_and_protocol"} <= set(dimensions)
            if verdict.dispute_type == "citation_dispute":
                assert "substantive_relevance" in dimensions
            for dimension in paper.dimensions:
                assert set(dimension.evidence_anchor_ids) <= anchors
    ranking_records = {(paper.paper_id, paper.original_rank, paper.fairness_reranked_rank) for verdict in result.verdicts for paper in verdict.compared_papers}
    if result.ethics_report.fairness.applied:
        assert result.ethics_report.fairness.rank_changes_count == sum(before != after for _, before, after in ranking_records)
    for anchor in result.evidence_anchors:
        if anchor.source_type == "external_literature":
            assert anchor.quote.strip()
            assert anchor.char_span is None  # Only an excerpt is available, not an external full text.
            continue
        source = case.paper_excerpt if anchor.source_type == "target_paper" else case.review_excerpt
        assert anchor.quote in source
        if anchor.char_span:
            start, end = anchor.char_span
            assert source[start:end] == anchor.quote
labels = {verdict["verdict"] for result in fixture["results"] for verdict in result["verdicts"]}
assert labels == {"supported", "unsubstantiated", "partially_supported", "abstained_insufficient_evidence"}
benchmark = BenchmarkSummary.model_validate_json((fixture_path.parent / "benchmark.json").read_text(encoding="utf-8"))
assert {method.method_id for method in benchmark.methods} == {"vanilla_llm", "youjukeping_agent"}
assert benchmark.conditions.excluded_ambiguous_count <= benchmark.conditions.evaluated_disputes_count
assert "offline" in benchmark.conditions.base_model_name
print(f"Validated {len(cases)} demo cases, {len(fixture['results'])} results, benchmark summary and all verdict/matrix references against shared contracts.")
