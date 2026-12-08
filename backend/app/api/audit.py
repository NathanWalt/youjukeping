"""Synchronous and 6-stage Server-Sent Events (SSE) audit execution endpoints."""

from __future__ import annotations

import asyncio
import json
import threading
from typing import AsyncIterator

import anyio
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from contracts.schemas import AuditRequest, AuditResult, SSEProgressEvent
from backend.app.services.orchestrator import AuditInputError, AuditOrchestrator

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])


def _format_sse_frame(event_name: str, single_line_json: str) -> str:
    sanitized = single_line_json.replace("\r", "").replace("\n", "")
    return f"event: {event_name}\ndata: {sanitized}\n\n"


def _persist_if_configured(app_state: object, result: AuditResult) -> None:
    audit_store = getattr(app_state, "audit_store", None)
    if audit_store is not None:
        audit_store.save_audit_result(result)


@router.post("/run", response_model=AuditResult)
async def run_audit_sync(payload: AuditRequest, request: Request) -> AuditResult:
    orchestrator: AuditOrchestrator = request.app.state.orchestrator
    try:
        hydrated = orchestrator.prepare_request(payload)
        result = await anyio.to_thread.run_sync(lambda: orchestrator.run_audit(hydrated))
    except AuditInputError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    await anyio.to_thread.run_sync(lambda: _persist_if_configured(request.app.state, result))
    return result


@router.post("/stream")
async def stream_audit(payload: AuditRequest, request: Request) -> StreamingResponse:
    orchestrator: AuditOrchestrator = request.app.state.orchestrator
    try:
        hydrated = orchestrator.prepare_request(payload)
    except AuditInputError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    app_state = request.app.state

    async def event_generator() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, str] | None] = asyncio.Queue()
        disconnected = threading.Event()

        def push(item: tuple[str, str] | None) -> None:
            if disconnected.is_set() and item is not None:
                return
            try:
                loop.call_soon_threadsafe(queue.put_nowait, item)
            except RuntimeError:
                pass

        def on_progress(event: SSEProgressEvent) -> None:
            if disconnected.is_set():
                return
            push(("progress", event.model_dump_json()))

        def worker() -> None:
            try:
                result = orchestrator.run_audit(hydrated, on_progress=on_progress)
                _persist_if_configured(app_state, result)
                push(("result", result.model_dump_json()))
            except AuditInputError as exc:
                push(("error", json.dumps({"message": str(exc)}, ensure_ascii=False)))
            except Exception:
                push(
                    (
                        "error",
                        json.dumps(
                            {"message": "核查引擎执行过程中发生内部异常，请稍后重试。"},
                            ensure_ascii=False,
                        ),
                    )
                )
            finally:
                push(None)

        worker_task = asyncio.create_task(asyncio.to_thread(worker))
        worker_task.add_done_callback(
            lambda t: t.exception() if not t.cancelled() else None
        )

        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                event_name, data_json = item
                yield _format_sse_frame(event_name, data_json)
        finally:
            disconnected.set()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
