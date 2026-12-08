"""Tests for SQLite persistence of human-in-the-loop reviews and ethics guardrail logs."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import BackendConfig
from backend.app.main import create_app


def test_human_review_lifecycle_and_ethics_event_logging(tmp_path: Path) -> None:
    runtime_dir = tmp_path / "runtime"
    synthetic_cases = Path(__file__).resolve().parents[2] / "engine" / "tests" / "fixtures" / "cases"
    cfg = BackendConfig(
        cases_dir=synthetic_cases,
        runtime_sandbox_dir=runtime_dir,
        audit_db_path=runtime_dir / "audit.db",
    )
    app = create_app(config=cfg)
    client = TestClient(app)

    # Run prompt-injection test case so injection & human-gate ethics events get persisted
    audit_resp = client.post(
        "/api/v1/audit/run",
        json={"case_id": "case_03_prompt_injection_attack"},
    )
    assert audit_resp.status_code == 200
    audit_data = audit_resp.json()
    audit_id = audit_data["audit_id"]
    assert audit_data["human_review_status"] == "pending"
    assert audit_data["ethics_report"]["injection_shield"]["detected"] is True

    # Submit human review override
    review_resp = client.post(
        "/api/v1/reviews/human-action",
        json={
            "audit_id": audit_id,
            "action": "reject_with_correction",
            "reviewer_note": "已人工核实该文稿夹带提示注入指令，维持拦截结论并补充对比说明。",
            "supplemental_evidence_url": "https://openreview.net/forum?id=example",
        },
    )
    assert review_resp.status_code == 200
    record = review_resp.json()
    assert record["audit_id"] == audit_id
    assert record["action"] == "reject_with_correction"

    # Verify stored AuditResult status transitioned to rejected_with_correction
    stored_result = app.state.audit_store.get_audit_result(audit_id)
    assert stored_result is not None
    assert stored_result.human_review_status == "rejected_with_correction"

    # Verify review history endpoint
    history_resp = client.get(f"/api/v1/reviews/{audit_id}/history")
    assert history_resp.status_code == 200
    history = history_resp.json()
    assert len(history) == 1
    assert history[0]["record_id"] == record["record_id"]

    # Verify ethics logs endpoint includes prompt injection & human review events
    logs_resp = client.get("/api/v1/ethics/logs")
    assert logs_resp.status_code == 200
    logs = logs_resp.json()
    event_types = {entry["event_type"] for entry in logs}
    assert "prompt_injection_intercepted" in event_types
    assert "human_review_reject_with_correction" in event_types


def test_human_review_rejects_unknown_audit_and_blank_note(tmp_path: Path) -> None:
    runtime_dir = tmp_path / "runtime"
    cfg = BackendConfig(
        runtime_sandbox_dir=runtime_dir,
        audit_db_path=runtime_dir / "audit.db",
    )
    client = TestClient(create_app(config=cfg))

    missing = client.post(
        "/api/v1/reviews/human-action",
        json={
            "audit_id": "audit_missing",
            "action": "approve",
            "reviewer_note": "核验通过",
        },
    )
    assert missing.status_code == 404

    audit_resp = client.post("/api/v1/audit/run", json={"case_id": "case_01_dreamdistribution_overclaim"})
    audit_id = audit_resp.json()["audit_id"]

    blank = client.post(
        "/api/v1/reviews/human-action",
        json={
            "audit_id": audit_id,
            "action": "approve",
            "reviewer_note": "   ",
        },
    )
    assert blank.status_code == 422
