"""Alignment invariants independent of AC labels or model quality."""
import hashlib
import json
from pathlib import Path

import pytest
from contracts.schemas import ClaimVerdict
from evaluation.alignment import align_target
from evaluation.audit_alignment import audit_saved_results, main as audit_main
from evaluation.benchmark_data import SEED_DATASET, inference_request, load_dataset
from evaluation.benchmark_methods import Prediction
from evaluation.run_ac_benchmark import score_case

FIRST = "Please compare the omitted baseline on the same task."
SECOND = "Also check the corresponding experimental protocol."
TARGET = FIRST + " " + SECOND


def claim(text=TARGET, label="supported", **kwargs):
    return ClaimVerdict(**({"claim_id": "c1", "source": "reviewer_claim", "dispute_type": "missing_baseline",
        "original_statement": text, "verdict": label, "confidence": 0.7, "reasoning": "Test", "recommendation": "Test"} | kwargs))


def align(verdicts, statement=TARGET, **kwargs):
    return align_target(**({"statement": statement, "source": "reviewer_claim", "dispute_type": "missing_baseline",
                            "matching": "review_fragments", "verdicts": verdicts} | kwargs))


def test_whitespace_is_normalized_but_negation_numbers_and_source_are_not():
    assert align([claim("  " + FIRST + "\n" + SECOND)]).status == "exact"
    assert align([claim(source="paper_claim")]).status == "wrong_source"
    assert align([claim(dispute_type="citation_dispute")]).status == "wrong_dispute_type"
    text = "The model does not outperform baseline A by 10 percent."
    assert align([claim(text.replace("does not", "does"))], text).verdict is None
    assert align([claim(text.replace("10", "20"))], text).verdict is None


def test_a_fragment_does_not_stand_for_the_entire_dispute():
    result = align([claim(FIRST)])
    assert result.status == "partial_coverage" and 0 < result.coverage < 1
    assert not result.aligned and result.verdict is None


def test_all_fragments_must_cover_the_target_and_agree_regardless_of_order():
    a, b = claim(FIRST), claim(SECOND, claim_id="c2")
    assert align([a, b]).status == "complete_fragments"
    assert align([b, a]).verdict == "supported"
    b.verdict = "unsubstantiated"
    result = align([a, b])
    assert result.status == "conflicting_fragment_labels" and result.coverage == 1
    b.source = "paper_claim"
    result = align([a, b])
    assert result.status == "partial_coverage"
    assert any(issue["reason"] == "wrong_source" for issue in result.issues)


def test_overlapping_fragments_can_cover_a_single_statement():
    text = "The missing baseline should be compared on the same dataset and the same metric."
    a = claim("The missing baseline should be compared on the same dataset")
    b = claim("compared on the same dataset and the same metric.", claim_id="c2")
    assert align([a, b], text).status == "complete_fragments"


def test_exact_target_takes_precedence_by_scope_not_by_a_favorable_label():
    result = align([claim(label="unsubstantiated"), claim(FIRST)])
    assert result.status == "exact" and result.verdict == "unsubstantiated"
    assert result.matched_indices == [0]


def test_duplicate_or_repeated_quotes_are_not_silently_combined():
    assert align([claim(), claim(claim_id="c2")]).status == "duplicate_exact"
    assert align([claim(FIRST), claim(FIRST, claim_id="c2")]).status == "duplicate_fragments"
    repeated = FIRST + " " + FIRST
    result = align([claim(FIRST)], repeated)
    assert not result.aligned
    assert any(issue["reason"] == "ambiguous_fragment_position" for issue in result.issues)


def test_review_bullet_can_be_omitted_but_content_cannot():
    assert align([claim(FIRST)], "* " + FIRST).status == "complete_fragments"
    text = FIRST + " The gain is not guaranteed for all tasks."
    result = align([claim(FIRST), claim("guaranteed for all tasks.", claim_id="c2")], text)
    assert result.status == "partial_coverage"


def test_empty_output_and_strict_exact_mode_are_explicit():
    assert align([]).status == "no_output"
    assert align([claim(FIRST)], matching="exact").status == "no_matching_text"
    assert align([claim()], statement=" ").status == "invalid_target"
    assert align([claim("Please cite A.")], "Please cite A.").status == "exact"


def test_changing_ac_reference_cannot_change_alignment():
    cases, _ = load_dataset(SEED_DATASET)
    case = cases[0].model_copy(deep=True)
    output = Prediction(model_name="test", verdicts=[claim(case.target_statement, source=case.target_source)])
    before = score_case(case, output)
    case.ac_reference_note = "A different private AC reference"
    case.reference = case.reference.model_copy(update={"verdict": "supported", "quote": case.ac_reference_note})
    after = score_case(case, output)
    assert before["alignment"] == after["alignment"]
    assert before["predicted_verdict"] == after["predicted_verdict"]
    assert before["agreement"] is False and after["agreement"] is True


def saved_file(tmp_path, full=False, matches=True):
    cases, metadata = load_dataset(SEED_DATASET); case = cases[0]
    verdict = claim(case.target_statement, source=case.target_source)
    record = {"case_id": case.case_id, "input_sha256": hashlib.sha256(inference_request(case).model_dump_json().encode()).hexdigest(),
              "error": None, "predicted_verdict": None, "target_missing_or_ambiguous": True,
              "matched_claims": [{"statement": verdict.original_statement, "source": verdict.source,
                                  "verdict": verdict.verdict, "confidence": verdict.confidence}] if matches else []}
    if full:
        record["raw_prediction"] = Prediction(model_name="test", verdicts=[verdict]).model_dump(mode="json")
    path = tmp_path / "saved.json"
    path.write_text(json.dumps({"dataset": metadata, "methods": {"vanilla_llm": {"cases": [record]}}}))
    return path


def test_legacy_missing_output_is_unknown_and_audit_never_rewrites_metrics(tmp_path):
    path = saved_file(tmp_path, matches=False)
    before = path.read_bytes()
    report = audit_saved_results(path, SEED_DATASET, tmp_path / "no-review.json")
    row = report["methods"]["vanilla_llm"]["cases"][0]
    assert row["alignment"]["status"] == "legacy_output_unavailable"
    assert not row["full_output_available"]
    assert report["model_calls"] == 0 and not report["metrics_recomputed"]
    assert path.read_bytes() == before
    assert report["source_details_sha256"] == hashlib.sha256(before).hexdigest()


def test_new_full_output_can_be_audited_including_unmatched_claims(tmp_path):
    path = saved_file(tmp_path, full=True, matches=False)
    report = audit_saved_results(path, SEED_DATASET, tmp_path / "no-review.json")
    row = report["methods"]["vanilla_llm"]["cases"][0]
    assert row["full_output_available"] and row["alignment"]["status"] == "exact"
    assert row["input_hash_verified"]
    assert not report["methods"]["vanilla_llm"]["dataset_complete"]


def test_input_hash_or_dataset_mismatch_blocks_audit(tmp_path):
    path = saved_file(tmp_path)
    data = json.loads(path.read_text()); data["methods"]["vanilla_llm"]["cases"][0]["input_sha256"] = "wrong"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="input"):
        audit_saved_results(path, SEED_DATASET, tmp_path / "none.json")
    data["dataset"]["sha256"] = "wrong"; path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="dataset"):
        audit_saved_results(path, SEED_DATASET, tmp_path / "none.json")


def test_audit_cli_cannot_overwrite_original_report(tmp_path, monkeypatch):
    path = saved_file(tmp_path); original = path.read_bytes()
    monkeypatch.setattr("sys.argv", ["audit", "--details", str(path), "--output", str(path)])
    with pytest.raises(SystemExit):
        audit_main()
    assert path.read_bytes() == original
    monkeypatch.setattr("sys.argv", ["audit", "--output", str(tmp_path / "benchmark_summary.json")])
    with pytest.raises(SystemExit):
        audit_main()


def test_runner_keeps_complete_output_and_alignment_diagnostics(tmp_path):
    from evaluation.benchmark_methods import Method
    from evaluation.run_ac_benchmark import run_benchmark
    cases, metadata = load_dataset(SEED_DATASET); case = cases[0]
    target = claim(case.target_statement, source=case.target_source)
    unrelated = claim("A different claim which must still remain available for diagnosis.", claim_id="unrelated")
    def infer(request):
        return Prediction(model_name="offline-adapter/no-model", verdicts=[target, unrelated])
    methods = [Method(name, name, infer, "test") for name in ["vanilla_llm", "youjukeping_agent"]]
    _, details = run_benchmark([case], metadata, methods, {"mode": "offline", "base_model_name": "offline-adapter/no-model"})
    row = details["methods"]["vanilla_llm"]["cases"][0]
    assert row["alignment"]["status"] == "exact"
    assert len(row["matched_claims"]) == 1 and len(row["raw_prediction"]["verdicts"]) == 2
    assert details["execution"]["alignment_policy"] == "source-span-v2"
    assert row["raw_prediction"]["verdicts"][1]["original_statement"] == unrelated.original_statement


def test_review_manifest_cannot_silently_change_reference_label(tmp_path):
    path = saved_file(tmp_path); cases, metadata = load_dataset(SEED_DATASET); case = cases[0]
    review = tmp_path / "review.json"
    review.write_text(json.dumps({"dataset_sha256": metadata["sha256"], "findings": [{"case_id": case.case_id,
        "original_expected_verdict": "supported", "target_excerpt": case.target_statement,
        "reference_excerpt": case.ac_reference_note}]}))
    assert case.reference.verdict != "supported"
    with pytest.raises(ValueError, match="reference label"):
        audit_saved_results(path, SEED_DATASET, review)
