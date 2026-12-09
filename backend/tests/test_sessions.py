"""Tests for isolated session upload sandbox and one-click physical file purge."""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

from backend.app.config import BackendConfig
from backend.app.main import create_app


def _make_pdf_bytes(text: str, author: str = "Confidential Researcher") -> bytes:
    doc = fitz.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), text)
        doc.set_metadata({"author": author, "title": "Test Upload Paper Title"})
        return doc.tobytes()
    finally:
        doc.close()


def test_upload_creates_sanitized_sandbox_and_purge_physically_deletes_files(
    tmp_path: Path,
) -> None:
    runtime_dir = tmp_path / "runtime"
    cfg = BackendConfig(
        runtime_sandbox_dir=runtime_dir,
        audit_db_path=runtime_dir / "audit.db",
    )
    client = TestClient(create_app(config=cfg))

    pdf_bytes = _make_pdf_bytes(
        "Test Upload Paper Title\nSection 1: Our method outperforms all baselines on WikiBench."
    )
    resp = client.post(
        "/api/v1/sessions/upload",
        files={"file": ("draft.pdf", pdf_bytes, "application/pdf")},
        data={"review_text": "Reviewer 1: Please compare with PriorNet (2024)."},
    )
    assert resp.status_code == 200
    body = resp.json()
    session_id = body["session_id"]
    assert session_id.startswith("sess_")
    assert body["paper_title"] == "Test Upload Paper Title"
    assert body["page_count"] == 1
    assert body["metadata_stripped"] is True
    assert "outperforms all baselines" in body["extracted_text"]

    session_dir = runtime_dir / "sessions" / session_id
    assert session_dir.is_dir()
    saved_pdf = (session_dir / "sanitized_document.pdf").read_bytes()
    assert b"Confidential Researcher" not in saved_pdf

    purge_resp = client.delete(f"/api/v1/sessions/{session_id}/purge")
    assert purge_resp.status_code == 200
    purge_body = purge_resp.json()
    assert purge_body["session_id"] == session_id
    assert purge_body["purged_files_count"] == 2
    assert not session_dir.exists()

    # Second purge (or preset-case session purge without uploaded files) is idempotent
    second_resp = client.delete(f"/api/v1/sessions/{session_id}/purge")
    assert second_resp.status_code == 200
    assert second_resp.json()["purged_files_count"] == 0


def test_upload_enforces_size_limit_and_purge_blocks_invalid_session_id(
    tmp_path: Path,
) -> None:
    runtime_dir = tmp_path / "runtime"
    cfg = BackendConfig(
        runtime_sandbox_dir=runtime_dir,
        audit_db_path=runtime_dir / "audit.db",
        max_upload_bytes=2048,
    )
    client = TestClient(create_app(config=cfg))

    oversized = b"%PDF-1.7\n" + (b"A" * 4096)
    resp = client.post(
        "/api/v1/sessions/upload",
        files={"file": ("huge.pdf", oversized, "application/pdf")},
    )
    assert resp.status_code == 413

    bad_purge = client.delete("/api/v1/sessions/.hidden_bad/purge")
    assert bad_purge.status_code == 400


@pytest.mark.parametrize("configured_limit", [None, "", "invalid", "52428800", "2048"])
def test_upload_limit_defaults_to_50_mb_and_allows_environment_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, configured_limit: str | None
) -> None:
    monkeypatch.delenv("BACKEND_MAX_UPLOAD_BYTES", raising=False)
    if configured_limit is not None:
        monkeypatch.setenv("BACKEND_MAX_UPLOAD_BYTES", configured_limit)
    config = BackendConfig.from_env(tmp_path / "missing.env")
    expected = 2048 if configured_limit == "2048" else 50 * 1024 * 1024
    assert config.max_upload_bytes == expected
    assert BackendConfig().max_upload_bytes == 50 * 1024 * 1024
