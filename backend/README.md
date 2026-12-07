# Backend Service (`backend/`)

FastAPI REST + SSE service providing:
- PDF parsing & author metadata stripping (`PyMuPDF`)
- Session temporary sandbox management & one-click physical purge (`/api/v1/sessions/{id}/purge`)
- `AuditOrchestrator` bridging HTTP/SSE endpoints with `EvidenceEngineProtocol`
- SQLite persistence for human-in-the-loop review actions and ethics guardrail audit logs

All request/response models import from `contracts.schemas` and follow `contracts/openapi_routes.md`.
