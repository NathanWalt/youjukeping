"""Tests for /api/v1/cases, /api/v1/cases/{case_id}, and /api/v1/eval/summary."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from contracts.schemas import BenchmarkSummary, PresetCaseDetail, PresetCaseSummary
from backend.app.api import cases_and_eval
from backend.app.config import BackendConfig
from backend.app.main import create_app


def test_cases_endpoints_load_golden_cases_and_exclude_eval_subset(
    tmp_path: Path,
) -> None:
    cfg = BackendConfig(
        runtime_sandbox_dir=tmp_path / "runtime",
        audit_db_path=tmp_path / "runtime" / "audit.db",
    )
    client = TestClient(create_app(config=cfg))

    list_resp = client.get("/api/v1/cases")
    assert list_resp.status_code == 200
    summaries = [PresetCaseSummary.model_validate(item) for item in list_resp.json()]
    case_ids = [s.case_id for s in summaries]
    assert case_ids == [
        "case_01_dreamdistribution_overclaim",
        "case_02_lotus_citation_dispute",
        "case_03_fedcof_unfounded_review",
    ]

    detail_resp = client.get("/api/v1/cases/case_01_dreamdistribution_overclaim")
    assert detail_resp.status_code == 200
    detail = PresetCaseDetail.model_validate(detail_resp.json())
    assert detail.case_id == "case_01_dreamdistribution_overclaim"
    assert detail.openreview_url == "https://openreview.net/forum?id=oQoQ4u6MQC"
    assert detail.ac_reference_note is None
    assert len(detail.paper_excerpt) > 1000

    # Eval subset file must never be exposed through /cases/{case_id}
    eval_file_resp = client.get("/api/v1/cases/iclr2025_eval_subset")
    assert eval_file_resp.status_code == 400

    not_found_resp = client.get("/api/v1/cases/case_999_unknown")
    assert not_found_resp.status_code == 404


@pytest.mark.parametrize("runner_exists", [False, True])
def test_eval_summary_returns_honest_placeholder_or_real_file(tmp_path: Path, monkeypatch, runner_exists: bool) -> None:
    # Isolate both repository layouts instead of assuming the frontend runner is absent.
    fake_root = tmp_path / "repo"
    if runner_exists:
        runner = fake_root / "evaluation" / "run_ac_benchmark.py"
        runner.parent.mkdir(parents=True)
        runner.write_text("# test runner placeholder\n", encoding="utf-8")
    monkeypatch.setattr(cases_and_eval, "ROOT", fake_root)
    eval_file = tmp_path / "benchmark_summary.json"
    cfg = BackendConfig(
        runtime_sandbox_dir=tmp_path / "runtime",
        audit_db_path=tmp_path / "runtime" / "audit.db",
        eval_summary_path=eval_file,
    )
    client = TestClient(create_app(config=cfg))

    placeholder_resp = client.get("/api/v1/eval/summary")
    assert placeholder_resp.status_code == 200
    placeholder = BenchmarkSummary.model_validate(placeholder_resp.json())
    assert placeholder.conditions.evaluated_papers_count == 0
    assert "尚未生成评测结果" in placeholder.limitations_note
    assert ("make eval" in placeholder.limitations_note) is runner_exists

    sample_payload = placeholder.model_dump()
    sample_payload["conditions"]["evaluated_papers_count"] = 10
    sample_payload["conditions"]["evaluated_disputes_count"] = 30
    sample_payload["limitations_note"] = "ICLR 2025 公开评审 10 篇 30 条争议实测结果。"
    eval_file.write_text(json.dumps(sample_payload, ensure_ascii=False), encoding="utf-8")

    real_resp = client.get("/api/v1/eval/summary")
    assert real_resp.status_code == 200
    loaded = BenchmarkSummary.model_validate(real_resp.json())
    assert loaded.conditions.evaluated_papers_count == 10
    assert loaded.conditions.evaluated_disputes_count == 30
