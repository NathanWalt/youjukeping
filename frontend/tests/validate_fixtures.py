"""Validate UI fixtures against the frozen Python contracts without network access."""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from contracts.schemas import AuditResult, PresetCaseDetail

fixture_path = Path(__file__).resolve().parents[1] / "src/lib/fixtures/demo.json"
fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
cases = {item["case_id"]: PresetCaseDetail.model_validate(item) for item in fixture["cases"]}
for item in fixture["results"]:
    result = AuditResult.model_validate(item)
    case = cases[result.case_id]
    anchors = {anchor.anchor_id for anchor in result.evidence_anchors}
    for verdict in result.verdicts:
        assert set(verdict.supporting_anchor_ids + verdict.opposing_anchor_ids) <= anchors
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
print(f"Validated {len(cases)} demo cases and {len(fixture['results'])} results against shared contracts.")
