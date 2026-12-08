"""Tests for /api/v1/audit/run and /api/v1/audit/stream SSE protocol compliance."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from contracts.schemas import AuditResult, SSEProgressEvent
from backend.app.config import BackendConfig
from backend.app.main import create_app


def _parse_sse_frames(raw_body: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    event_name = "message"
    data_lines: list[str] = []
    for line in raw_body.splitlines():
        if line == "":
            if data_lines:
                frames.append((event_name, json.loads("\n".join(data_lines))))
                data_lines = []
                event_name = "message"
            continue
        if line.startswith("event: "):
            event_name = line[len("event: ") :].strip()
        elif line.startswith("data: "):
            data_lines.append(line[len("data: ") :])
    if data_lines:
        frames.append((event_name, json.loads("\n".join(data_lines))))
    return frames


def test_sync_audit_run_returns_validated_result(tmp_path: Path) -> None:
    cfg = BackendConfig(
        runtime_sandbox_dir=tmp_path / "runtime",
        audit_db_path=tmp_path / "runtime" / "audit.db",
    )
    client = TestClient(create_app(config=cfg))
    resp = client.post("/api/v1/audit/run", json={"case_id": "case_02_lotus_citation_dispute", "dispute_type": "citation_dispute"})
    assert resp.status_code == 200
    result = AuditResult.model_validate(resp.json())
    assert result.case_id == "case_02_lotus_citation_dispute"
    assert len(result.verdicts) >= 1


def test_sse_stream_emits_6_stages_and_final_result(tmp_path: Path) -> None:
    cfg = BackendConfig(
        runtime_sandbox_dir=tmp_path / "runtime",
        audit_db_path=tmp_path / "runtime" / "audit.db",
    )
    client = TestClient(create_app(config=cfg))
    with client.stream(
        "POST",
        "/api/v1/audit/stream",
        json={"case_id": "case_01_dreamdistribution_overclaim"},
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers.get("content-type", "")
        raw = "".join(resp.iter_text())

    frames = _parse_sse_frames(raw)
    progress_events = [
        SSEProgressEvent.model_validate(payload)
        for kind, payload in frames
        if kind == "progress"
    ]
    result_events = [
        AuditResult.model_validate(payload)
        for kind, payload in frames
        if kind == "result"
    ]

    assert len(result_events) == 1
    completed_steps = [e.step_index for e in progress_events if e.status == "completed"]
    assert completed_steps == [1, 2, 3, 4, 5, 6]
    assert frames[-1][0] == "result"


def test_audit_endpoints_reject_invalid_payloads_before_streaming(tmp_path: Path) -> None:
    cfg = BackendConfig(
        runtime_sandbox_dir=tmp_path / "runtime",
        audit_db_path=tmp_path / "runtime" / "audit.db",
    )
    client = TestClient(create_app(config=cfg))

    empty_resp = client.post("/api/v1/audit/stream", json={})
    assert empty_resp.status_code == 422

    missing_case_resp = client.post(
        "/api/v1/audit/run",
        json={"case_id": "case_does_not_exist"},
    )
    assert missing_case_resp.status_code == 404
