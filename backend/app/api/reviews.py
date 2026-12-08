"""Human-in-the-loop review actions and anonymized ethics audit log endpoints."""

from __future__ import annotations

import anyio
from fastapi import APIRouter, HTTPException, Query, Request

from contracts.schemas import HumanReviewActionRequest, HumanReviewRecord
from backend.app.security import get_request_owner_hash
from backend.app.storage.audit_store import (
    AuditNotFoundError,
    AuditOwnershipError,
    AuditStore,
)

router = APIRouter(prefix="/api/v1", tags=["reviews-and-ethics"])


@router.post("/reviews/human-action", response_model=HumanReviewRecord)
async def submit_human_review_action(
    payload: HumanReviewActionRequest,
    request: Request,
) -> HumanReviewRecord:
    store: AuditStore = request.app.state.audit_store
    owner_hash = get_request_owner_hash(request)
    try:
        return await anyio.to_thread.run_sync(
            lambda: store.record_human_action(
                payload,
                requester_owner_hash=owner_hash,
            )
        )
    except AuditOwnershipError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except AuditNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/reviews/{audit_id}/history", response_model=list[HumanReviewRecord])
async def get_human_review_history(
    audit_id: str,
    request: Request,
) -> list[HumanReviewRecord]:
    store: AuditStore = request.app.state.audit_store
    owner_hash = get_request_owner_hash(request)
    try:
        return await anyio.to_thread.run_sync(
            lambda: store.list_human_reviews(
                audit_id,
                requester_owner_hash=owner_hash,
            )
        )
    except AuditOwnershipError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except AuditNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/ethics/logs")
async def get_ethics_guardrail_logs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    session_id: str | None = Query(default=None),
) -> list[dict]:
    store: AuditStore = request.app.state.audit_store
    owner_hash = get_request_owner_hash(request)
    try:
        return await anyio.to_thread.run_sync(
            lambda: store.list_ethics_events(
                limit=limit,
                session_id=session_id,
                requester_owner_hash=owner_hash,
            )
        )
    except AuditOwnershipError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
