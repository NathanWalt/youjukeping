# API Route & SSE Streaming Contract (`/api/v1`)

All HTTP endpoints exposed by `backend/` and consumed by `frontend/` MUST follow these exact paths and payload types from `contracts/schemas.py` / `contracts/types.ts`.

## 1. Health & Runtime Info

- **`GET /api/v1/health`**
  - Response `200 OK`:
    ```json
    {
      "status": "ok",
      "engine_mode": "real | fallback_stub",
      "version": "0.1.0"
    }
    ```

## 2. Curated Public Cases (`data/cases/*.json`)

- **`GET /api/v1/cases`**
  - Response `200 OK`: `PresetCaseSummary[]`
- **`GET /api/v1/cases/{case_id}`**
  - Response `200 OK`: `PresetCaseDetail`

## 3. Document Upload & Temporary Session Privacy Lifecycle

- **`POST /api/v1/sessions/upload`**
  - `multipart/form-data`: `file` (PDF), optional `review_text` (string)
  - Parses PDF text by page, strips PDF author/creator privacy metadata, stores temporary working artifacts inside isolated session folder.
  - Response `200 OK`:
    ```json
    {
      "session_id": "sess_...",
      "paper_title": "...",
      "page_count": 12,
      "extracted_text": "...",
      "metadata_stripped": true
    }
    ```
- **`DELETE /api/v1/sessions/{session_id}/purge`**
  - Physically deletes temporary uploaded files and cached session payloads (Ethics Dimension 3: Privacy Lifecycle).
  - Response `200 OK`: `SessionPurgeResponse`

## 4. Evidence & Ethics Audit Execution (Sync + SSE Stream)

- **`POST /api/v1/audit/run`**
  - Request Body: `AuditRequest`
  - Response `200 OK`: `AuditResult`
- **`POST /api/v1/audit/stream`**
  - Request Body: `AuditRequest`
  - Response `200 OK` (`text/event-stream`):
    - Emits `event: progress` with JSON `SSEProgressEvent` across the 6 stages (`parse_document`, `extract_claims`, `retrieve_literature`, `compare_conditions`, `ethics_guardrails`, `synthesize_verdict`).
    - Emits final `event: result` with JSON `AuditResult`.
    - On fatal error, emits `event: error` with `{"message": "..."}`.

## 5. Human-in-the-Loop Accountability & Ethics Logs

- **`POST /api/v1/reviews/human-action`**
  - Request Body: `HumanReviewActionRequest`
  - Persists user approval, error-correction note, or supplemental evidence link into SQLite audit trail and updates `AuditResult.human_review_status`.
  - Response `200 OK`: `HumanReviewRecord`
- **`GET /api/v1/reviews/{audit_id}/history`**
  - Response `200 OK`: `HumanReviewRecord[]`
- **`GET /api/v1/ethics/logs`**
  - Returns recent anonymized ethics guardrail events (injection blocks, privacy redactions, human overrides) for transparency inspection.

## 6. AC Reference Agreement Evaluation Summary

- **`GET /api/v1/eval/summary`**
  - Reads latest `evaluation/results/benchmark_summary.json` (or fallback sample with explicit disclosure if benchmark not yet run) conforming to `BenchmarkSummary`.
  - Response `200 OK`: `BenchmarkSummary`
