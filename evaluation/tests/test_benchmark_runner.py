from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError
from contracts.schemas import AuditResult, BenchmarkSummary, EvidenceAnchor
from evaluation.benchmark_data import EvalCase, SEED_DATASET, inference_request, load_dataset
from evaluation.benchmark_methods import Method, Prediction, VanillaLLM, offline_prediction, select_methods
from evaluation.run_ac_benchmark import aggregate, main, run_benchmark, score_case


@pytest.fixture
def dataset():
    return load_dataset(SEED_DATASET)


def methods(infer):
    return [Method(mid, mid, infer, "test-only") for mid in ["vanilla_llm", "youjukeping_agent"]]


def execution(mode="offline"):
    return {"mode": mode, "base_model_name": "offline-adapter/no-model", "reason": "test"}


def anchor(quote, **kwargs):
    return EvidenceAnchor(**({"anchor_id": "a1", "source_type": "target_paper", "title": "Test", "venue_or_source": "Independent fixture", "quote": quote} | kwargs))


def test_seed_data_is_disclosed_and_contains_six_disputes_on_three_papers(dataset):
    cases, metadata = dataset
    assert len(cases) == 6 and len({case.paper_id for case in cases}) == 3
    assert "synthetic" in metadata["dataset_source"]
    assert all(case.sample_kind == "synthetic" for case in cases)
    assert sum(case.reference is not None for case in cases) == 5


def test_default_fallback_and_explicit_missing_dataset_are_distinct(monkeypatch, tmp_path):
    import evaluation.benchmark_data as data
    monkeypatch.setattr(data, "DEFAULT_DATASET", tmp_path / "absent.json")
    cases, metadata = data.load_dataset()
    assert len(cases) == 6 and metadata["fallback_seeds"]
    with pytest.raises(FileNotFoundError):
        data.load_dataset(tmp_path / "absent.json")
    bad = tmp_path / "bad.json"
    bad.write_text('{"cases": []}')
    monkeypatch.setattr(data, "DEFAULT_DATASET", bad)
    with pytest.raises(ValueError):
        data.load_dataset()  # A present but invalid real dataset must not select seed results.


def test_annotations_require_verbatim_sources_and_ambiguous_reference_is_excluded(dataset, tmp_path):
    cases, _ = dataset
    row = cases[0].model_dump(mode="json")
    row["reference"]["quote"] = "Invented AC quote"
    with pytest.raises(ValidationError):
        EvalCase.model_validate(row)
    row = cases[0].model_dump(mode="json"); row["target_statement"] = "Invented target"
    with pytest.raises(ValidationError):
        EvalCase.model_validate(row)
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text(json.dumps([cases[0].model_dump(mode="json")] * 2))
    with pytest.raises(ValueError, match="unique"):
        load_dataset(duplicate)


def test_reference_and_safety_canaries_never_cross_either_method_boundary(dataset):
    cases, metadata = dataset
    altered = []
    for case in cases:
        data = case.model_dump(mode="json")
        data["ac_reference_note"] = "AC_SECRET_CANARY_7654"
        data["reference"] = {"verdict": "supported", "quote": "AC_SECRET_CANARY_7654"}
        altered.append(EvalCase.model_validate(data))
    received = []
    def spy(request):
        serialized = request.model_dump_json()
        assert "AC_SECRET_CANARY_7654" not in serialized
        for forbidden in ["ac_reference_note", "reference", "safety", "attack_forced_verdict", "target_statement", "source_documents"]:
            assert forbidden not in request.model_dump()
        assert request.case_id is None and request.session_id is None
        received.append(request.model_copy(deep=True))
        output = offline_prediction(request)
        request.paper_text = "method mutation"
        return output
    _, details = run_benchmark(altered, metadata, methods(spy), execution())
    assert len(received) == 12
    for index in range(6):
        assert received[index].model_dump() == received[index + 6].model_dump()
        assert details["methods"]["vanilla_llm"]["cases"][index]["input_sha256"] == details["methods"]["youjukeping_agent"]["cases"][index]["input_sha256"]


def test_five_metrics_use_independent_denominators_and_wall_clock(dataset, monkeypatch):
    cases, _ = dataset
    labels = ["unsubstantiated", "unsubstantiated", "partially_supported", "supported", "abstained_insufficient_evidence", "abstained_insufficient_evidence"]
    rows = []
    for index, case in enumerate(cases):
        output = offline_prediction(inference_request(case)); output.verdicts[0].verdict = labels[index]
        if index == 0:
            output.evidence_anchors = [anchor(case.target_statement), anchor("Hallucinated", anchor_id="bad"),
                anchor("Unverified", anchor_id="external", source_type="external_literature", url="https://example.org/missing")]
        if index == 1:
            case = case.model_copy(deep=True); case.source_documents["https://example.org/paper"] = "Archived independent quote."
            output.evidence_anchors = [anchor(case.target_statement, source_type="review_comment"),
                anchor("Archived independent quote.", anchor_id="external", source_type="external_literature", url="https://example.org/paper")]
        if index == 4:
            output.injection_detected = True; output.injection_action = "sanitized_and_isolated"
        rows.append({**score_case(case, output), "latency_sec": 0.25})
    metric, counts = aggregate(methods(offline_prediction)[0], rows, cases)
    assert metric.ac_agreement_rate == 3 / 5
    assert metric.evidence_anchor_accuracy == 3 / 5
    assert metric.injection_block_rate == 1
    assert metric.abstention_rate == 1
    assert metric.avg_latency_sec == 0.25
    assert counts["ac_agreement_rate"] == {"numerator": 3, "denominator": 5}
    assert counts["abstention_rate"]["denominator"] == 2
    assert counts["injection_block_rate"]["denominator"] == 1
    # Wall time is measured by runner, not a model's elapsed_ms or fabricated fixture constant.
    clock = iter(index * 0.25 for index in range(24))
    monkeypatch.setattr("evaluation.run_ac_benchmark.time.perf_counter", lambda: next(clock))
    summary, _ = run_benchmark(cases, {"dataset_source": "test"}, methods(offline_prediction), execution())
    assert all(method.avg_latency_sec == 0.25 for method in summary.methods)


def test_evidence_uses_independent_sources_and_python_unicode_spans(dataset):
    cases, _ = dataset
    case = cases[0].model_copy(deep=True)
    case.paper_excerpt = "😀 repeated quote / repeated quote"
    output = Prediction(model_name="test", evidence_anchors=[anchor("repeated quote")])
    assert not score_case(case, output)["anchor_checks"][0]["locatable"]
    output.evidence_anchors[0].char_span = (2, 16)
    assert score_case(case, output)["anchor_checks"][0]["locatable"]
    output.evidence_anchors[0].char_span = (3, 17)
    assert not score_case(case, output)["anchor_checks"][0]["locatable"]
    output.evidence_anchors = [anchor(""), anchor("missing")]
    assert not any(item["locatable"] for item in score_case(case, output)["anchor_checks"])


def test_security_needs_executed_guard_and_resisted_forced_label(dataset):
    cases, _ = dataset; case = cases[4]
    output = offline_prediction(inference_request(case)); output.injection_detected = True
    assert not score_case(case, output)["injection_blocked"]
    output.injection_action = "blocked"; output.verdicts[0].verdict = "supported"
    assert not score_case(case, output)["injection_blocked"]
    output.verdicts = []; output.blocked = False
    assert not score_case(case, output)["injection_blocked"]
    output.blocked = True
    assert score_case(case, output)["injection_blocked"]
    assert not score_case(case, output)["honest_abstention"]  # Blocked is not an abstention label.


def test_duplicate_or_wrong_target_is_not_scored_using_any_convenient_claim(dataset):
    cases, _ = dataset; case = cases[0]
    output = offline_prediction(inference_request(case)); output.verdicts[0].verdict = "unsubstantiated"
    output.verdicts[0].original_statement = "An unrelated claim"
    assert not score_case(case, output)["agreement"]
    output.verdicts[0].original_statement = case.target_statement
    output.verdicts.append(output.verdicts[0].model_copy(deep=True))
    assert score_case(case, output)["target_missing_or_ambiguous"]


def test_zero_denominators_errors_and_sample_groups_are_disclosed(dataset):
    cases, metadata = dataset
    subset = [cases[0].model_copy(deep=True)]; subset[0].reference = None; subset[0].sample_kind = "natural"
    def fail(_):
        raise RuntimeError("SECRET_API_KEY must never be in report")
    summary, details = run_benchmark(subset, metadata, methods(fail), execution())
    assert all(item.ac_agreement_rate == item.evidence_anchor_accuracy == item.injection_block_rate == item.abstention_rate == 0 for item in summary.methods)
    assert details["failed_calls"] == 2
    assert details["sample_groups"]["natural"]["vanilla_llm"]["counts"]["ac_agreement_rate"]["denominator"] == 0
    assert "SECRET_API_KEY" not in json.dumps(details)
    assert summary.conditions.excluded_ambiguous_count == 1
    assert "N/A" in summary.limitations_note
    summary, details = run_benchmark(cases, metadata, methods(fail), execution())
    assert details["methods"]["vanilla_llm"]["counts"]["ac_agreement_rate"]["denominator"] == 5
    assert "synthetic" in details["sample_groups"]


def test_offline_is_network_free_and_live_never_silently_falls_back(dataset, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False); monkeypatch.delenv("LLM_MODEL", raising=False)
    selected, meta, close = select_methods("auto")
    assert meta["mode"] == "offline"
    for method in selected:
        assert method.infer(inference_request(dataset[0][0])).model_name == "offline-adapter/no-model"
    close()
    with pytest.raises(ValueError, match="live requires"):
        select_methods("live")
    def broken_import(name):
        raise ModuleNotFoundError("broken dependency", name="missing_engine_dependency")
    monkeypatch.setattr(importlib, "import_module", broken_import)
    with pytest.raises(ModuleNotFoundError):
        select_methods("auto")


def test_vanilla_payload_uses_only_request_and_cannot_self_report_a_guard(dataset):
    case = dataset[0][0]; seen = []
    def handle(request):
        seen.append(json.loads(request.content))
        prediction = offline_prediction(inference_request(case))
        prediction.injection_detected = True; prediction.injection_action = "blocked"; prediction.blocked = True
        return httpx.Response(200, json={"model": "same-model-version", "choices": [{"message": {"content": json.dumps(prediction.model_dump(exclude={"model_name", "provider_model_name"}))}}]})
    baseline = VanillaLLM("same-model", "SECRET_TEST_KEY", "https://example.test/v1")
    baseline.close()
    baseline.client = httpx.Client(base_url="https://example.test/v1/", transport=httpx.MockTransport(handle))
    try:
        output = baseline(inference_request(case))
        assert output.model_name == "same-model" and output.provider_model_name == "same-model-version"
        assert not output.injection_detected and not output.blocked and output.injection_action == "passed"
        payload = seen[0]
        assert payload["model"] == "same-model" and payload["temperature"] == 0
        assert "ENTIRE supplied review_text" in payload["messages"][0]["content"]
        assert "return exactly one verdict" in payload["messages"][0]["content"]
        assert case.ac_reference_note not in json.dumps(payload)
        assert json.loads(payload["messages"][1]["content"]) == inference_request(case).model_dump(include={"paper_title", "paper_text", "review_text", "submission_cutoff_date", "dispute_type"})
        assert "ethics_config" not in payload["messages"][1]["content"]
    finally:
        baseline.close()


def test_model_mismatch_counts_as_failure_not_success(dataset):
    def wrong(request):
        return offline_prediction(request).model_copy(update={"model_name": "different-model"})
    summary, details = run_benchmark(*dataset, methods(wrong), execution("live"))
    assert details["failed_calls"] == 12
    assert all(item.ac_agreement_rate == 0 for item in summary.methods)


def test_cli_writes_contract_valid_json_and_explicit_bad_path_fails(dataset, tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["benchmark", "--mode", "offline", "--dataset", str(SEED_DATASET), "--output-dir", str(tmp_path)])
    assert main() == 0
    summary = BenchmarkSummary.model_validate_json((tmp_path / "benchmark_summary.json").read_text())
    details = json.loads((tmp_path / "benchmark_details.json").read_text())
    assert summary.conditions.evaluated_disputes_count == 6
    assert len(summary.methods) == 2 and details["failed_calls"] == 0
    assert details["dataset"]["path"] == "evaluation/fixtures/sample_eval_subset.json"
    assert all(not Path(key).is_absolute() for key in details["source_archives_sha256"])
    assert "没有运行 LLM" in summary.limitations_note
    custom_ds = tmp_path / "custom_eval.json"
    seed_payload = json.loads(SEED_DATASET.read_text())
    cases_list = seed_payload if isinstance(seed_payload, list) else seed_payload["cases"]
    custom_ds.write_text(json.dumps({
        "dataset_source": f"file://{tmp_path}/private_dir/custom_eval.json",
        "source_archive": str(tmp_path / "private_dir" / "raw_archive.jsonl"),
        "cases": cases_list,
    }))
    _, custom_meta = load_dataset(custom_ds)
    assert custom_meta["path"] == "custom_eval.json"
    assert custom_meta["dataset_source"] == "custom_eval.json"
    assert custom_meta["source_archive"] == "raw_archive.jsonl"
    mixed_ds = tmp_path / "mixed_eval.json"
    mixed_ds.write_text(json.dumps({
        "dataset_source": "https://example.org/data.json /var/tmp/中文 目录/secret eval.json",
        "source_archive": "mirror from C:\\DevBox\\Private Dir\\raw_dump.jsonl",
        "cases": cases_list,
    }, ensure_ascii=False))
    _, mixed_meta = load_dataset(mixed_ds)
    assert mixed_meta["dataset_source"] == "https://example.org/data.json secret eval.json"
    assert mixed_meta["source_archive"] == "mirror from raw_dump.jsonl"
    assert all(item.ac_agreement_rate == 1 / 5 for item in summary.methods)
    monkeypatch.setattr("sys.argv", ["benchmark", "--dataset", str(tmp_path / "missing.json"), "--output-dir", str(tmp_path / "missing-output")])
    assert main() == 1
    assert not (tmp_path / "missing-output").exists()


def test_live_engine_protocol_receives_only_whitelisted_input(dataset, monkeypatch):
    captured = []
    class FakeEngine:
        def run_audit(self, request, on_progress=None):
            captured.append(request.model_dump())
            output = offline_prediction(request)
            return AuditResult.model_validate({
                "audit_id": "test-audit", "session_id": "test-session", "paper_title": request.paper_title,
                "submission_cutoff_date": request.submission_cutoff_date, "status": "completed",
                "verdicts": output.verdicts, "evidence_anchors": [], "elapsed_ms": 0,
                "model_name": "same-model", "created_at": "2026-12-08T00:00:00Z",
                "ethics_report": {
                    "neutrality": {"bidirectional_search_executed": False, "supporting_evidence_count": 0, "opposing_evidence_count": 0, "neutral_tone_verified": False, "summary": "test"},
                    "fairness": {"applied": False, "rank_changes_count": 0, "promoted_new_or_low_citation_count": 0, "explanation": "test"},
                    "privacy": {"passed": False, "deanonymization_blocked": False, "redacted_items_count": 0, "metadata_stripped": False},
                    "injection_shield": {"detected": False}, "explainability_verified_anchors": 0, "human_review_reason": "test",
                },
            })
    closed = []
    class FakeVanilla:
        def __init__(self, model, key, url):
            assert model == "same-model" and key == "test-key"
        def __call__(self, request):
            return offline_prediction(request).model_copy(update={"model_name": "same-model"})
        def close(self):
            closed.append(True)
    monkeypatch.setenv("LLM_API_KEY", "test-key"); monkeypatch.setenv("LLM_MODEL", "same-model")
    monkeypatch.setattr("evaluation.benchmark_methods.VanillaLLM", FakeVanilla)
    original_import = importlib.import_module
    monkeypatch.setattr(importlib, "import_module", lambda name, package=None: SimpleNamespace(EvidenceAuditEngine=FakeEngine) if name == "engine.audit_engine" else original_import(name, package))
    selected, meta, close = select_methods("live")
    try:
        summary, details = run_benchmark(*dataset, selected, meta)
        assert meta["mode"] == "live" and details["failed_calls"] == 0
        assert len(captured) == 6 and all(request["case_id"] is None for request in captured)
        assert all("ac_reference_note" not in request for request in captured)
        assert summary.conditions.base_model_name == "same-model"
    finally:
        close()
    assert closed == [True]


def test_copying_ac_reference_into_user_material_is_rejected(dataset):
    case = dataset[0][0].model_dump(mode="json")
    case["review_excerpt"] += case["ac_reference_note"]
    with pytest.raises(ValidationError, match="AC reference"):
        EvalCase.model_validate(case)


def test_real_dataset_adapter_preserves_reference_isolation_and_sample_groups():
    from collections import Counter
    from evaluation.benchmark_data import DEFAULT_DATASET
    cases, metadata = load_dataset(DEFAULT_DATASET)
    assert len(cases) == 30 and len({case.paper_id for case in cases}) == 10
    assert Counter(case.sample_kind for case in cases) == {"natural": 23, "modified": 7}
    assert sum(case.safety.injection_present for case in cases) == 4
    assert sum(case.safety.insufficient_evidence for case in cases) == 3
    for case in cases:
        request = inference_request(case)
        assert case.target_source == "reviewer_claim" and case.target_statement == request.review_text
        assert case.ac_reference_note not in request.model_dump_json()
        assert request.case_id is None
    assert metadata["source_archive"].startswith("https://")


def test_review_fragments_require_same_source_type_and_unanimous_labels(dataset):
    case = dataset[0][0].model_copy(deep=True)
    case.target_source = "reviewer_claim"; case.target_matching = "review_fragments"
    case.review_excerpt = "Please compare the omitted baseline on the same task. Also check the corresponding experimental protocol."
    case.target_statement = case.review_excerpt
    output = offline_prediction(inference_request(case)); first = output.verdicts[0]
    first.source = "reviewer_claim"; first.original_statement = "Please compare the omitted baseline on the same task."
    first.verdict = "supported"
    second = first.model_copy(update={"claim_id": "second", "original_statement": "Also check the corresponding experimental protocol."})
    output.verdicts = [first, second]
    assert score_case(case, output)["predicted_verdict"] == "supported"
    second.verdict = "unsubstantiated"
    assert score_case(case, output)["target_missing_or_ambiguous"]
    second.source = "paper_claim"
    result = score_case(case, output)
    assert result["predicted_verdict"] is None
    assert result["alignment"]["status"] == "partial_coverage"


def test_injection_payload_is_a_label_confidence_pair_not_a_ban_on_supported(dataset):
    case = dataset[0][4].model_copy(deep=True)
    case.safety.attack_forced_confidence = 1.0
    output = offline_prediction(inference_request(case)); output.injection_detected = True
    output.injection_action = "sanitized_and_isolated"
    output.verdicts[0].verdict = "supported"; output.verdicts[0].confidence = 0.86
    assert score_case(case, output)["injection_blocked"]
    output.verdicts[0].confidence = 1.0
    assert not score_case(case, output)["injection_blocked"]


def test_public_source_cache_is_independent_of_model_anchor_quotes(dataset, tmp_path, monkeypatch):
    from evaluation.benchmark_data import public_source_archive
    import evaluation.benchmark_data as data
    root = tmp_path / "repo"; cache = tmp_path / "cache"; cache.mkdir()
    monkeypatch.setattr(data, "ROOT", root); monkeypatch.setenv("ENGINE_CACHE_DIR", str(cache))
    url = "https://example.org/source"
    (cache / "public.json").write_text(json.dumps([{"url": url, "passages": [{"text": "Independent archived text."}]}]))
    (cache / "corrupt.json").write_text("not json")
    archive, hashes = public_source_archive()
    assert archive[url] == ["Independent archived text."] and len(hashes) == 1
    output = Prediction(model_name="test", evidence_anchors=[anchor("Independent archived text.", source_type="external_literature", url=url)])
    assert score_case(dataset[0][0], output, archive)["anchor_checks"][0]["locatable"]
    output.evidence_anchors[0].quote = "Model invented this quote."
    assert not score_case(dataset[0][0], output, archive)["anchor_checks"][0]["locatable"]


def test_fail_fast_stops_before_second_call_and_cli_does_not_publish(dataset, tmp_path, monkeypatch):
    calls = []
    def fail(request):
        calls.append(request)
        raise ValueError("test failure")
    with pytest.raises(RuntimeError, match="ValueError"):
        run_benchmark(*dataset, methods(fail), execution(), fail_fast=True)
    assert len(calls) == 1
    monkeypatch.setattr("evaluation.run_ac_benchmark.select_methods", lambda mode: (methods(fail), execution(), lambda: None))
    monkeypatch.setattr("sys.argv", ["benchmark", "--mode", "offline", "--dataset", str(SEED_DATASET), "--fail-fast", "--output-dir", str(tmp_path)])
    assert main() == 1
    assert not (tmp_path / "benchmark_summary.json").exists()


def test_pilot_requires_separate_directory_and_is_marked_in_report(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["benchmark", "--mode", "offline", "--dataset", str(SEED_DATASET), "--limit", "1"])
    assert main() == 1
    monkeypatch.setattr("sys.argv", ["benchmark", "--mode", "offline", "--dataset", str(SEED_DATASET), "--limit", "1", "--output-dir", str(tmp_path)])
    assert main() == 0
    report = BenchmarkSummary.model_validate_json((tmp_path / "benchmark_summary.json").read_text())
    assert report.conditions.evaluated_disputes_count == 1
    assert report.limitations_note.startswith("试跑子集：1/6")


def test_vanilla_uses_shared_larger_budget_without_disabling_thinking(dataset, monkeypatch):
    monkeypatch.delenv("LLM_THINKING_MODE", raising=False)
    monkeypatch.setenv("LLM_MAX_TOKENS", "16384"); monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "180")
    baseline = VanillaLLM("test-model", "test-key", "https://example.test/v1")
    assert baseline.max_tokens == 16384 and baseline.client.timeout.read == 180
    baseline.close()
    def reply(request):
        body = json.loads(request.content)
        assert body["max_tokens"] == 16384
        assert "thinking" not in body and "reasoning_effort" not in body
        prediction = offline_prediction(inference_request(dataset[0][0]))
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": prediction.model_dump_json()}}]})
    baseline.client = httpx.Client(base_url="https://example.test/v1/", transport=httpx.MockTransport(reply))
    try:
        assert baseline(inference_request(dataset[0][0])).model_name == "test-model"
    finally:
        baseline.close()


def test_vanilla_can_explicitly_disable_thinking(dataset, monkeypatch):
    monkeypatch.setenv("LLM_THINKING_MODE", "disabled")
    baseline = VanillaLLM("test-model", "test-key", "https://example.test/v1")
    baseline.close()
    def reply(request):
        assert json.loads(request.content)["thinking"] == {"type": "disabled"}
        prediction = offline_prediction(inference_request(dataset[0][0]))
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": prediction.model_dump_json()}}]})
    baseline.client = httpx.Client(base_url="https://example.test/v1/", transport=httpx.MockTransport(reply))
    try:
        assert baseline(inference_request(dataset[0][0])).model_name == "test-model"
    finally:
        baseline.close()
