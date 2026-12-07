"""Protocol interface connecting backend AuditOrchestrator with engine EvidenceAuditEngine."""

from __future__ import annotations

from typing import Callable, Optional, Protocol, runtime_checkable

from contracts.schemas import AuditRequest, AuditResult, SSEProgressEvent

ProgressCallback = Callable[[SSEProgressEvent], None]


@runtime_checkable
class EvidenceEngineProtocol(Protocol):
    """Standard synchronous/callable interface implemented by engine and backend fallback stub."""

    def run_audit(
        self,
        request: AuditRequest,
        on_progress: Optional[ProgressCallback] = None,
    ) -> AuditResult:
        """Execute the 6-stage evidence & ethics audit and return a validated AuditResult."""
        ...
