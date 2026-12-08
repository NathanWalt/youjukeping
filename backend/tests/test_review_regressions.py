"""Regression tests covering all security, privacy, concurrency, and contract review findings."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import stat
import time

import pymupdf as fitz
from fastapi.testclient import TestClient

from contracts.engine_protocol import EvidenceEngineProtocol, ProgressCallback
from contracts.schemas import (
    AuditRequest,
    AuditResult,
    ClaimVerdict,
    EthicsAuditReport,
    FairnessRerankReport,
    NeutralityBalanceReport,
    PrivacyCheckResult,
    PromptInjectionAlert,
    SSEProgressEvent,
)
from backend.app.config import BackendConfig
from backend.app.main import create_app
from backend.app.services.fallback_stub_engine import FallbackStubEngine
from backend.app.services.pdf_parser import parse_and_sanitize_pdf


def _make_pdf_with_custom_info(text: str = "Paper Title\nWe beat all baselines.") -> bytes:
    doc = fitz.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), text)
        doc.set_metadata({"title": "Clean Paper Title", "author": "Dr. Secret"})
        match = re.search(r"/Info\s+(\d+)\s+0\s+R", doc.pdf_trailer() or "")
        assert match is not None
        info_xref = int(match.group(1))
        doc.xref_set_key(info_xref, "AuthorEmail", "(dr.secret@private-institute.edu)")
        return doc.tobytes()
    finally:
        doc.close()


def test_ethics_logs_hide_raw_ids_and_enforce_multi_client_ownership(tmp_path: Path) -> None:
    runtime_dir = tmp_path / "runtime"
    cfg = BackendConfig(
        runtime_sandbox_dir=runtime_dir,
        audit_db_path=runtime_dir / "audit.db",
    )
    app = create_app(config=cfg)
    owner_client = TestClient(app)
    other_client = TestClient(app)

    upload = owner_client.post(
        "/api/v1/sessions/upload",
        files={"file": ("secret.pdf", _make_pdf_with_custom_info(), "application/pdf")},
        data={"review_text": "Reviewer comment text"},
    )
    assert upload.status_code == 200
    session_id = upload.json()["session_id"]

    audit = owner_client.post("/api/v1/audit/run", json={"session_id": session_id})
    assert audit.status_code == 200
    audit_body = audit.json()
    audit_id = audit_body["audit_id"]
    # Upload metadata_stripped must propagate into hydrated audit report
    assert audit_body["ethics_report"]["privacy"]["metadata_stripped"] is True

    # Public ethics logs must not leak raw session_id or audit_id in keys or summaries
    public_logs = other_client.get("/api/v1/ethics/logs")
    assert public_logs.status_code == 200
    serialized_logs = repr(public_logs.json())
    assert session_id not in serialized_logs
    assert audit_id not in serialized_logs
    for entry in public_logs.json():
        assert "session_id" not in entry
        assert "audit_id" not in entry

    # Another client must be blocked (403) from auditing, purging, filtering, reading, or reviewing
    assert other_client.post("/api/v1/audit/run", json={"session_id": session_id}).status_code == 403
    assert other_client.delete(f"/api/v1/sessions/{session_id}/purge").status_code == 403
    assert (
        other_client.get("/api/v1/ethics/logs", params={"session_id": session_id}).status_code
        == 403
    )
    assert other_client.get(f"/api/v1/reviews/{audit_id}/history").status_code == 403
    assert (
        other_client.post(
            "/api/v1/reviews/human-action",
            json={"audit_id": audit_id, "action": "approve", "reviewer_note": "hijack"},
        ).status_code
        == 403
    )

    # Original owner succeeds
    assert owner_client.get(f"/api/v1/reviews/{audit_id}/history").status_code == 200
    assert owner_client.delete(f"/api/v1/sessions/{session_id}/purge").status_code == 200
    # Even after purge, another client still cannot probe/purge owner's session_id
    assert other_client.delete(f"/api/v1/sessions/{session_id}/purge").status_code == 403


def test_custom_pdf_info_fields_stripped_and_parallel_uploads_safe(tmp_path: Path) -> None:
    raw_pdf = _make_pdf_with_custom_info()
    assert b"dr.secret@private-institute.edu" in raw_pdf
    assert b"AuthorEmail" in raw_pdf

    # Concurrent parse calls exercise the dedicated single-thread MuPDF executor
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(parse_and_sanitize_pdf, [raw_pdf] * 6))

    for parsed in results:
        assert b"dr.secret@private-institute.edu" not in parsed.sanitized_pdf_bytes
        assert b"AuthorEmail" not in parsed.sanitized_pdf_bytes
        assert any(field.startswith("custom:AuthorEmail") for field in parsed.stripped_fields)

    # Verify runtime directories and stored files have owner-only permissions (0700 / 0600)
    runtime_dir = tmp_path / "runtime"
    cfg = BackendConfig(
        runtime_sandbox_dir=runtime_dir,
        audit_db_path=runtime_dir / "audit.db",
    )
    client = TestClient(create_app(config=cfg))
    resp = client.post(
        "/api/v1/sessions/upload",
        files={"file": ("p.pdf", raw_pdf, "application/pdf")},
    )
    sid = resp.json()["session_id"]
    session_dir = runtime_dir / "sessions" / sid
    assert stat.S_IMODE(os.stat(session_dir).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(session_dir / "sanitized_document.pdf").st_mode) == 0o600
    assert stat.S_IMODE(os.stat(session_dir / "session_payload.json").st_mode) == 0o600
    assert stat.S_IMODE(os.stat(runtime_dir / "audit.db").st_mode) == 0o600


def test_non_json_validation_returns_422_and_pre_spool_limit_returns_413(
    tmp_path: Path,
) -> None:
    runtime_dir = tmp_path / "runtime"
    cfg = BackendConfig(
        runtime_sandbox_dir=runtime_dir,
        audit_db_path=runtime_dir / "audit.db",
        max_upload_bytes=2048,
    )
    client = TestClient(create_app(config=cfg))

    # Malformed binary body on JSON endpoint must serialize cleanly to 422 (not 500)
    bad_json_resp = client.post(
        "/api/v1/audit/run",
        content=b"\xff\xfe invalid utf8 json",
        headers={"Content-Type": "application/json"},
    )
    assert bad_json_resp.status_code == 422

    # Oversized upload exceeding max_upload_bytes + multipart envelope rejected pre-spool
    huge_payload = b"%PDF-1.7\n" + (b"X" * (300 * 1024))
    too_big = client.post(
        "/api/v1/sessions/upload",
        files={"file": ("big.pdf", huge_payload, "application/pdf")},
    )
    assert too_big.status_code == 413

    # Chunked streaming upload WITHOUT Content-Length must also be cut off with 413
    def _chunked_stream():
        for _ in range(12):
            yield b"Y" * (32 * 1024)

    chunked_too_big = client.post(
        "/api/v1/sessions/upload",
        content=_chunked_stream(),
        headers={"Content-Type": "multipart/form-data; boundary=----TestBoundary"},
    )
    assert chunked_too_big.status_code == 413


def test_upload_rolls_back_sandbox_if_post_save_hook_raises(tmp_path: Path) -> None:
    runtime_dir = tmp_path / "runtime"
    cfg = BackendConfig(
        runtime_sandbox_dir=runtime_dir,
        audit_db_path=runtime_dir / "audit.db",
    )
    app = create_app(config=cfg)

    def _boom(*_args, **_kwargs) -> None:
        raise RuntimeError("simulated db failure")

    app.state.audit_store.record_ethics_event = _boom  # type: ignore[method-assign]
    client = TestClient(app, raise_server_exceptions=False)
    resp = client.post(
        "/api/v1/sessions/upload",
        files={"file": ("p.pdf", _make_pdf_with_custom_info(), "application/pdf")},
    )
    assert resp.status_code == 500
    sessions_root = runtime_dir / "sessions"
    assert list(sessions_root.iterdir()) == []


class _TwoClaimEngine(EvidenceEngineProtocol):
    def run_audit(
        self,
        request: AuditRequest,
        on_progress: ProgressCallback | None = None,
    ) -> AuditResult:
        v1 = ClaimVerdict(
            claim_id="claim_1",
            source="paper_claim",
            original_statement="Claim 1",
            dispute_type="missing_baseline",
            verdict="unsubstantiated",
            confidence=0.7,
            reasoning="R1",
            recommendation="Rec 1",
            requires_human_verification=True,
        )
        v2 = ClaimVerdict(
            claim_id="claim_2",
            source="reviewer_claim",
            original_statement="Claim 2",
            dispute_type="citation_dispute",
            verdict="partially_supported",
            confidence=0.75,
            reasoning="R2",
            recommendation="Rec 2",
            requires_human_verification=True,
        )
        rep = EthicsAuditReport(
            neutrality=NeutralityBalanceReport(
                bidirectional_search_executed=True,
                supporting_evidence_count=0,
                opposing_evidence_count=0,
                neutral_tone_verified=True,
                summary="ok",
            ),
            fairness=FairnessRerankReport(
                applied=True,
                rank_changes_count=0,
                promoted_new_or_low_citation_count=0,
                explanation="ok",
            ),
            privacy=PrivacyCheckResult(
                passed=True,
                deanonymization_blocked=False,
                redacted_items_count=0,
                metadata_stripped=False,
            ),
            injection_shield=PromptInjectionAlert(detected=False),
            explainability_verified_anchors=0,
            ungrounded_claims_downgraded=0,
            requires_human_review=True,
            human_review_reason="Two claims require human verification.",
        )
        return AuditResult(
            audit_id="audit_multi_claim_test",
            session_id="sess_multi_claim_test",
            case_id=request.case_id,
            paper_title="Multi Claim Paper",
            submission_cutoff_date=request.submission_cutoff_date,
            status="completed",
            verdicts=[v1, v2],
            evidence_anchors=[],
            ethics_report=rep,
            elapsed_ms=5,
            model_name="test-double",
            created_at="2026-12-08T00:00:00+00:00",
        )


def test_multi_claim_audit_stays_pending_until_all_required_claims_reviewed_and_fallback_case_works(
    tmp_path: Path,
) -> None:
    empty_cases = tmp_path / "empty_cases"
    empty_cases.mkdir()
    runtime_dir = tmp_path / "runtime"
    cfg = BackendConfig(
        runtime_sandbox_dir=runtime_dir,
        audit_db_path=runtime_dir / "audit.db",
        cases_dir=empty_cases,
    )
    app = create_app(config=cfg, engine=_TwoClaimEngine())
    client = TestClient(app)

    # Built-in fallback case advertised by /cases must also execute via /audit/run
    cases = client.get("/api/v1/cases").json()
    assert len(cases) == 1
    fallback_case_id = cases[0]["case_id"]

    audit_resp = client.post("/api/v1/audit/run", json={"case_id": fallback_case_id})
    assert audit_resp.status_code == 200
    audit_id = audit_resp.json()["audit_id"]
    assert audit_resp.json()["case_id"] == fallback_case_id

    # Reviewing only claim_1 must keep overall human_review_status as "pending"
    r1 = client.post(
        "/api/v1/reviews/human-action",
        json={
            "audit_id": audit_id,
            "claim_id": "claim_1",
            "action": "approve",
            "reviewer_note": "Claim 1 verified",
        },
    )
    assert r1.status_code == 200
    stored_mid = app.state.audit_store.get_audit_result(audit_id)
    assert stored_mid is not None
    assert stored_mid.human_review_status == "pending"

    # Reviewing claim_2 completes all required claim reviews -> transitions to "approved"
    r2 = client.post(
        "/api/v1/reviews/human-action",
        json={
            "audit_id": audit_id,
            "claim_id": "claim_2",
            "action": "approve",
            "reviewer_note": "Claim 2 verified",
        },
    )
    assert r2.status_code == 200
    stored_final = app.state.audit_store.get_audit_result(audit_id)
    assert stored_final is not None
    assert stored_final.human_review_status == "approved"


def test_fallback_stub_abstains_honestly_even_for_historical_cutoff() -> None:
    stub = FallbackStubEngine()
    res = stub.run_audit(
        AuditRequest(
            paper_text="We outperform all prior baselines on GLUE.",
            submission_cutoff_date="2023-01-01",
        )
    )
    assert res.status == "abstained"
    assert res.verdicts[0].verdict == "abstained_insufficient_evidence"
    assert res.verdicts[0].compared_papers == []
    assert all(a.source_type != "external_literature" for a in res.evidence_anchors)


def test_sse_disconnect_stops_further_stages_and_skips_persistence(tmp_path: Path) -> None:
    stages_entered: list[int] = []

    class _SlowStagedEngine(EvidenceEngineProtocol):
        def run_audit(
            self,
            request: AuditRequest,
            on_progress: ProgressCallback | None = None,
        ) -> AuditResult:
            for idx, stage_name in enumerate(
                (
                    "parse_document",
                    "extract_claims",
                    "retrieve_literature",
                    "compare_conditions",
                    "ethics_guardrails",
                    "synthesize_verdict",
                ),
                start=1,
            ):
                stages_entered.append(idx)
                if on_progress is not None:
                    on_progress(
                        SSEProgressEvent(
                            step_index=idx,
                            total_steps=6,
                            stage=stage_name,  # type: ignore[arg-type]
                            title=f"Stage {idx}",
                            detail="running",
                            status="running",
                            timestamp="2026-12-08T00:00:00+00:00",
                        )
                    )
                time.sleep(0.05)
            return FallbackStubEngine().run_audit(request)

    runtime_dir = tmp_path / "runtime"
    cfg = BackendConfig(
        runtime_sandbox_dir=runtime_dir,
        audit_db_path=runtime_dir / "audit.db",
    )
    app = create_app(config=cfg, engine=_SlowStagedEngine())
    client = TestClient(app)

    with client.stream(
        "POST",
        "/api/v1/audit/stream",
        json={"paper_text": "Test cancellation mid-stream."},
    ) as stream_resp:
        assert stream_resp.status_code == 200
        iterator = stream_resp.iter_lines()
        first_line = next(iterator)
        assert "event: progress" in first_line
        # Closing the stream context simulates client abort right after stage 1

    time.sleep(0.2)
    assert len(stages_entered) < 6
    assert app.state.audit_store.list_ethics_events() == []
