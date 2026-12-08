"""Evidence retrieval, comparability verification, and six-dimension ethics engine."""

from .audit_engine import EvidenceAuditEngine


def create_engine() -> EvidenceAuditEngine:
    return EvidenceAuditEngine()


__all__ = ["EvidenceAuditEngine", "create_engine"]
