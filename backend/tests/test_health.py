"""Tests for FastAPI bootstrap, CORS headers, and /api/v1/health."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import BackendConfig
from backend.app.main import create_app


def test_health_endpoint_reports_ok_and_real_engine(tmp_path: Path) -> None:
    cfg = BackendConfig(
        runtime_sandbox_dir=tmp_path / "runtime",
        audit_db_path=tmp_path / "runtime" / "audit.db",
    )
    client = TestClient(create_app(config=cfg))
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["engine_mode"] in {"real", "fallback_stub"}
    assert payload["engine_mode"] == "real"
    assert payload["version"] == "0.1.0"
    assert isinstance(payload["llm_online"], bool)
    assert isinstance(payload["llm_model"], str)


def test_cors_preflight_allows_frontend_origin(tmp_path: Path) -> None:
    cfg = BackendConfig(
        runtime_sandbox_dir=tmp_path / "runtime",
        audit_db_path=tmp_path / "runtime" / "audit.db",
    )
    client = TestClient(create_app(config=cfg))
    response = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:3000"
