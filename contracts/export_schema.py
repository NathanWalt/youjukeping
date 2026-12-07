"""Export and verify JSON Schema from contracts.schemas."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from contracts.schemas import (
    AuditRequest,
    AuditResult,
    BenchmarkSummary,
    HumanReviewActionRequest,
    HumanReviewRecord,
    PresetCaseDetail,
    SessionPurgeResponse,
    SSEProgressEvent,
)

CONTRACT_PATH = Path(__file__).resolve().parent / "audit_contract.json"


def build_bundle() -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "YouJuKePing Frozen Cross-Layer Contract",
        "version": "1.0.0",
        "models": {
            "AuditRequest": AuditRequest.model_json_schema(),
            "AuditResult": AuditResult.model_json_schema(),
            "SSEProgressEvent": SSEProgressEvent.model_json_schema(),
            "HumanReviewActionRequest": HumanReviewActionRequest.model_json_schema(),
            "HumanReviewRecord": HumanReviewRecord.model_json_schema(),
            "SessionPurgeResponse": SessionPurgeResponse.model_json_schema(),
            "PresetCaseDetail": PresetCaseDetail.model_json_schema(),
            "BenchmarkSummary": BenchmarkSummary.model_json_schema(),
        },
    }


def main() -> int:
    bundle = build_bundle()
    serialized = json.dumps(bundle, ensure_ascii=False, indent=2) + "\n"
    if "--check" in sys.argv:
        if not CONTRACT_PATH.exists():
            print("Contract file missing:", CONTRACT_PATH, file=sys.stderr)
            return 1
        current = CONTRACT_PATH.read_text(encoding="utf-8")
        if current != serialized:
            print("Contract schema out of sync. Run `make export-contracts`.", file=sys.stderr)
            return 1
        print("Contract schema check passed.")
        return 0

    CONTRACT_PATH.write_text(serialized, encoding="utf-8")
    print(f"Exported frozen contract schema to {CONTRACT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
