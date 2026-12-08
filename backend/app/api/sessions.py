"""Session upload and temporary file purge endpoints (/api/v1/sessions/*)."""

from __future__ import annotations

import anyio
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from contracts.schemas import SessionPurgeResponse
from backend.app.config import BackendConfig
from backend.app.services.pdf_parser import PdfParseError, parse_and_sanitize_pdf
from backend.app.services.session_sandbox import InvalidSessionIdError, SessionSandbox

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])
CHUNK_SIZE = 64 * 1024


async def _read_bounded_upload(upload: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"上传 PDF 超过大小限制（最大允许 {max_bytes // (1024 * 1024)} MB）。",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/upload")
async def upload_session_pdf(
    request: Request,
    file: UploadFile = File(...),
    review_text: str = Form(default=""),
) -> dict:
    cfg: BackendConfig = request.app.state.config
    sandbox: SessionSandbox = request.app.state.sandbox

    raw_bytes = await _read_bounded_upload(file, cfg.max_upload_bytes)
    if not raw_bytes:
        raise HTTPException(status_code=422, detail="上传的 PDF 文件为空。")

    filename = file.filename or "uploaded.pdf"
    try:
        parsed = await anyio.to_thread.run_sync(
            lambda: parse_and_sanitize_pdf(raw_bytes, fallback_filename=filename)
        )
    except PdfParseError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    stored = await anyio.to_thread.run_sync(
        lambda: sandbox.create_upload_session(parsed, review_text=review_text)
    )

    audit_store = getattr(request.app.state, "audit_store", None)
    if audit_store is not None:
        await anyio.to_thread.run_sync(
            lambda: audit_store.record_ethics_event(
                event_type="privacy_metadata_stripped",
                session_id=stored.session_id,
                audit_id=None,
                summary=f"上传 PDF 已自动剥离隐私元数据字段：{', '.join(parsed.stripped_fields) or '无残留敏感字段'}",
            )
        )

    return {
        "session_id": stored.session_id,
        "paper_title": stored.paper_title,
        "page_count": stored.page_count,
        "extracted_text": stored.extracted_text,
        "metadata_stripped": stored.metadata_stripped,
    }


@router.delete("/{session_id}/purge", response_model=SessionPurgeResponse)
async def purge_session_files(session_id: str, request: Request) -> SessionPurgeResponse:
    sandbox: SessionSandbox = request.app.state.sandbox
    try:
        response = await anyio.to_thread.run_sync(lambda: sandbox.purge_session(session_id))
    except InvalidSessionIdError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    audit_store = getattr(request.app.state, "audit_store", None)
    if audit_store is not None:
        await anyio.to_thread.run_sync(
            lambda: audit_store.record_ethics_event(
                event_type="session_files_purged",
                session_id=response.session_id,
                audit_id=None,
                summary=response.message,
            )
        )

    return response
