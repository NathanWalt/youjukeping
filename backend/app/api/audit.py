"""Synchronous and 6-stage Server-Sent Events (SSE) audit execution endpoints."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from typing import AsyncIterator, Literal

import anyio
from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

from contracts.schemas import AuditRequest, AuditResult, SSEProgressEvent
from backend.app.security import get_request_owner_hash
from backend.app.services.orchestrator import AuditInputError, AuditOrchestrator

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])
logger = logging.getLogger(__name__)


class _StreamCancelledError(Exception):
    """Raised inside on_progress to abort audit execution when the SSE client disconnects."""


def _format_sse_frame(event_name: str, single_line_json: str) -> str:
    sanitized = single_line_json.replace("\r", "").replace("\n", "")
    return f"event: {event_name}\ndata: {sanitized}\n\n"


def _persist_if_configured(app_state: object, result: AuditResult, owner_hash: str) -> None:
    audit_store = getattr(app_state, "audit_store", None)
    if audit_store is not None:
        audit_store.save_audit_result(result, owner_hash=owner_hash)


async def _lookup_known_session_owner(app_state: object, session_id: str | None) -> str | None:
    if not session_id:
        return None
    audit_store = getattr(app_state, "audit_store", None)
    if audit_store is None:
        return None
    return await anyio.to_thread.run_sync(
        lambda: audit_store.get_session_owner(session_id.strip())
    )


@router.post("/run", response_model=AuditResult)
async def run_audit_sync(
    payload: AuditRequest,
    request: Request,
    audit_mode: Literal["standard", "fast"] = Header(default="standard", alias="X-Audit-Mode"),
) -> AuditResult:
    orchestrator: AuditOrchestrator = request.app.state.orchestrator
    owner_hash = get_request_owner_hash(request)
    known_owner = await _lookup_known_session_owner(request.app.state, payload.session_id)

    try:
        plan = await anyio.to_thread.run_sync(
            lambda: orchestrator.prepare_plan(
                payload,
                requester_owner_hash=owner_hash,
                known_session_owner=known_owner,
            )
        )
        result = await anyio.to_thread.run_sync(
            lambda: orchestrator.execute_plan(
                plan, thinking_mode="disabled" if audit_mode == "fast" else None
            )
        )
    except AuditInputError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    await anyio.to_thread.run_sync(
        lambda: _persist_if_configured(request.app.state, result, owner_hash)
    )
    return result


@router.post("/stream")
async def stream_audit(
    payload: AuditRequest,
    request: Request,
    audit_mode: Literal["standard", "fast"] = Header(default="standard", alias="X-Audit-Mode"),
) -> StreamingResponse:
    orchestrator: AuditOrchestrator = request.app.state.orchestrator
    owner_hash = get_request_owner_hash(request)
    known_owner = await _lookup_known_session_owner(request.app.state, payload.session_id)

    try:
        plan = await anyio.to_thread.run_sync(
            lambda: orchestrator.prepare_plan(
                payload,
                requester_owner_hash=owner_hash,
                known_session_owner=known_owner,
            )
        )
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
                raise _StreamCancelledError()
            push(("progress", event.model_dump_json()))

        def worker() -> None:
            try:
                if disconnected.is_set():
                    return
                result = orchestrator.execute_plan(
                    plan, on_progress=on_progress,
                    thinking_mode="disabled" if audit_mode == "fast" else None,
                )
                if disconnected.is_set():
                    return
                _persist_if_configured(app_state, result, owner_hash)
                push(("result", result.model_dump_json()))
            except _StreamCancelledError:
                return
            except AuditInputError as exc:
                push(("error", json.dumps({"message": str(exc)}, ensure_ascii=False)))
            except Exception:
                logger.exception("Unhandled error during SSE audit stream execution")
                if not disconnected.is_set():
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
            idle_ticks = 0
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=0.15)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        disconnected.set()
                        break
                    idle_ticks += 1
                    if idle_ticks >= 100:
                        idle_ticks = 0
                        yield ": keepalive\n\n"
                    continue
                idle_ticks = 0
                if item is None:
                    break
                if await request.is_disconnected():
                    disconnected.set()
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
            "X-Audit-Mode": audit_mode,
        },
    )
