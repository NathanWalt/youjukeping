"""End-to-end user journey test across upload, real SSE audit, human review, and file purge."""

from __future__ import annotations

import json
from pathlib import Path

import fitz
from fastapi.testclient import TestClient

from contracts.schemas import AuditResult, SSEProgressEvent
from backend.app.config import BackendConfig
from backend.app.main import create_app


def _create_manuscript_pdf() -> bytes:
    doc = fitz.open()
    try:
        p1 = doc.new_page()
        p1.insert_text(
            (72, 72),
            "SparseContextLM: Fast Long-Context Inference\n"
            "Abstract\n"
            "Our model outperforms all existing baselines on LongBench-QA and GovReport.",
        )
        p2 = doc.new_page()
        p2.insert_text(
            (72, 72),
            "Section 4.2 Experimental Protocol\n"
            "We evaluate accuracy on LongBench-QA using 8xA100 GPUs.",
        )
        doc.set_metadata(
            {
                "title": "SparseContextLM: Fast Long-Context Inference",
                "author": "Hidden Author Identity <author@private-lab.org>",
                "creator": "LaTeX with hyperref",
            }
        )
        return doc.tobytes()
    finally:
        doc.close()


def test_full_user_lifecycle_with_real_engine(tmp_path: Path) -> None:
    runtime_dir = tmp_path / "runtime"
    cfg = BackendConfig(
        runtime_sandbox_dir=runtime_dir,
        audit_db_path=runtime_dir / "audit.db",
    )
    app = create_app(config=cfg)
    client = TestClient(app)

    # 1. Health check reports real engine wired
    health = client.get("/api/v1/health").json()
    assert health["status"] == "ok"
    assert health["engine_mode"] == "real"

    # 2. Upload manuscript PDF with hidden author metadata + reviewer comment
    upload_resp = client.post(
        "/api/v1/sessions/upload",
        files={"file": ("manuscript.pdf", _create_manuscript_pdf(), "application/pdf")},
        data={
            "review_text": (
                "Reviewer 2: The paper claims to outperform all existing baselines on LongBench-QA "
                "but omits PriorLongNet published in April 2024."
            )
        },
    )
    assert upload_resp.status_code == 200
    upload_data = upload_resp.json()
    session_id = upload_data["session_id"]
    assert upload_data["page_count"] == 2
    assert upload_data["metadata_stripped"] is True

    # 3. Stream 6-stage SSE audit referencing only session_id (verifies session hydration)
    with client.stream(
        "POST",
        "/api/v1/audit/stream",
        json={"session_id": session_id, "submission_cutoff_date": "2024-10-01"},
    ) as stream_resp:
        assert stream_resp.status_code == 200
        raw_sse = "".join(stream_resp.iter_text())

    progress_steps: list[int] = []
    final_result: AuditResult | None = None
    event_kind = "message"
    for line in raw_sse.splitlines():
        if line.startswith("event: "):
            event_kind = line[7:].strip()
        elif line.startswith("data: "):
            payload = json.loads(line[6:])
            if event_kind == "progress":
                ev = SSEProgressEvent.model_validate(payload)
                if ev.status == "completed":
                    progress_steps.append(ev.step_index)
            elif event_kind == "result":
                final_result = AuditResult.model_validate(payload)

    assert progress_steps == [1, 2, 3, 4, 5, 6]
    assert final_result is not None
    assert final_result.session_id == session_id
    assert final_result.paper_title == "SparseContextLM: Fast Long-Context Inference"
    assert len(final_result.verdicts) >= 1

    # 4. Human-in-the-loop verification action on specific claim
    first_claim_id = final_result.verdicts[0].claim_id
    bad_claim_resp = client.post(
        "/api/v1/reviews/human-action",
        json={
            "audit_id": final_result.audit_id,
            "claim_id": "claim_nonexistent",
            "action": "approve",
            "reviewer_note": "Testing invalid claim guard",
        },
    )
    assert bad_claim_resp.status_code == 404

    ok_review_resp = client.post(
        "/api/v1/reviews/human-action",
        json={
            "audit_id": final_result.audit_id,
            "claim_id": first_claim_id,
            "action": "approve",
            "reviewer_note": "已对照原文锚点核实该基线遗漏提示成立，计划在修订稿补充实验对比。",
        },
    )
    assert ok_review_resp.status_code == 200

    history = client.get(f"/api/v1/reviews/{final_result.audit_id}/history").json()
    assert len(history) == 1
    assert history[0]["claim_id"] == first_claim_id

    # 5. Purge temporary uploaded files and verify ethics trail
    purge_resp = client.delete(f"/api/v1/sessions/{session_id}/purge")
    assert purge_resp.status_code == 200
    assert purge_resp.json()["purged_files_count"] == 2
    assert not (runtime_dir / "sessions" / session_id).exists()

    ethics_logs = client.get(
        "/api/v1/ethics/logs",
        params={"session_id": session_id},
    ).json()
    logged_types = {item["event_type"] for item in ethics_logs}
    assert "privacy_metadata_stripped" in logged_types
    assert "human_review_approve" in logged_types
    assert "session_files_purged" in logged_types
