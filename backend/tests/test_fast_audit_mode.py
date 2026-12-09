"""Request-scoped fast mode reaches model calls without changing global settings."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Lock

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from backend.app.config import BackendConfig
from backend.app.main import create_app
from backend.app.services.fallback_stub_engine import FallbackStubEngine
from backend.app.services.orchestrator import AuditOrchestrator
from backend.app.services.session_sandbox import SessionSandbox
from contracts.schemas import AuditResult
from engine.audit_engine import EvidenceAuditEngine
from engine.config import EngineConfig
from engine.llm_client import StructuredClient


class Answer(BaseModel):
    answer: int


def probe_app(tmp_path, monkeypatch, override=None, barrier=None):
    import engine

    base_config = EngineConfig(api_key="test-only", thinking_mode=override)
    monkeypatch.setattr(EngineConfig, "from_env", classmethod(lambda cls, env_file=None: base_config))
    calls = []
    lock = Lock()

    class ProbeEngine:
        def __init__(self, config, cases_dir):
            self.config = config
            self.cases_dir = cases_dir

        def run_audit(self, request, on_progress=None):
            if barrier:
                barrier.wait(timeout=5)

            def reply(http_request):
                body = json.loads(http_request.content)
                with lock:
                    calls.append({"paper": request.paper_text, "body": body})
                return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": '{"answer":1}'}}]})

            result = StructuredClient(self.config, httpx.MockTransport(reply)).complete(
                "Return JSON.", {}, Answer, lambda: Answer(answer=0),
                thinking="enabled", reasoning_effort="medium",
            )
            assert result.used_model
            return FallbackStubEngine(cases_dir=self.cases_dir).run_audit(request, on_progress).model_copy(
                update={"model_name": self.config.model}
            )

    monkeypatch.setattr(engine, "EvidenceAuditEngine", ProbeEngine)
    config = BackendConfig(runtime_sandbox_dir=tmp_path / "runtime", audit_db_path=tmp_path / "runtime/audit.db")
    return create_app(config=config), calls, base_config


@pytest.mark.parametrize("route", ["run", "stream"])
@pytest.mark.parametrize("override", [None, "enabled", "disabled"])
def test_fast_mode_is_request_scoped_and_standard_keeps_config(tmp_path, monkeypatch, route, override):
    app, calls, base = probe_app(tmp_path, monkeypatch, override)
    with TestClient(app) as client:
        fast = client.post(f"/api/v1/audit/{route}", json={"paper_text": "Fast audit material."}, headers={"X-Audit-Mode": "fast", "Origin": "http://localhost:3000"})
        standard = client.post(f"/api/v1/audit/{route}", json={"paper_text": "Standard audit material."})
    assert fast.status_code == standard.status_code == 200
    assert len(calls) == 2
    assert calls[0]["body"]["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in calls[0]["body"]
    expected = override or "enabled"
    assert calls[1]["body"]["thinking"] == {"type": expected}
    assert ("reasoning_effort" in calls[1]["body"]) is (expected != "disabled")
    assert base.thinking_mode == override
    if route == "stream":
        assert fast.headers["X-Audit-Mode"] == "fast"
        assert standard.headers["X-Audit-Mode"] == "standard"
        assert "x-audit-mode" in fast.headers["access-control-expose-headers"].lower()
        assert "event: result" in fast.text
    else:
        AuditResult.model_validate(fast.json())


def test_parallel_fast_and_standard_requests_cannot_change_each_others_policy(tmp_path, monkeypatch):
    app, calls, base = probe_app(tmp_path, monkeypatch, barrier=Barrier(2))

    def run(mode):
        with TestClient(app) as client:
            return client.post("/api/v1/audit/run", json={"paper_text": mode}, headers={"X-Audit-Mode": mode})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(run, ["fast", "standard"]))
    assert all(response.status_code == 200 for response in responses)
    by_mode = {call["paper"]: call["body"] for call in calls}
    assert by_mode["fast"]["thinking"] == {"type": "disabled"}
    assert by_mode["standard"]["thinking"] == {"type": "enabled"}
    assert base.thinking_mode is None


@pytest.mark.parametrize("route", ["run", "stream"])
def test_invalid_execution_mode_is_rejected_before_model_calls(tmp_path, monkeypatch, route):
    app, calls, _ = probe_app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        response = client.post(f"/api/v1/audit/{route}", json={"paper_text": "Input."}, headers={"X-Audit-Mode": "unknown"})
    assert response.status_code == 422
    assert calls == []


def test_injected_real_engine_is_cloned_for_fast_mode(tmp_path):
    bodies = []

    def reply(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"answer":1}'}}]})

    original = EvidenceAuditEngine(config=EngineConfig(api_key="test-only"), transport=httpx.MockTransport(reply))
    config = BackendConfig(runtime_sandbox_dir=tmp_path / "runtime", audit_db_path=tmp_path / "runtime/audit.db")
    orchestrator = AuditOrchestrator(config, SessionSandbox(config.runtime_sandbox_dir), engine=original)
    fast, *_ = orchestrator._build_active_engine(thinking_mode="disabled")
    standard, *_ = orchestrator._build_active_engine()
    assert fast is not original and standard is original
    assert fast.config.thinking_mode == "disabled" and original.config.thinking_mode is None
    fast.client.complete("Return JSON.", {}, Answer, lambda: Answer(answer=0), thinking="enabled", reasoning_effort="medium")
    standard.client.complete("Return JSON.", {}, Answer, lambda: Answer(answer=0), thinking="enabled", reasoning_effort="medium")
    assert bodies[0]["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in bodies[0]
    assert bodies[1]["thinking"] == {"type": "enabled"}
