# AGENTS.md — Engineering Architecture & Module Boundaries

## Project Overview

**有据可评 (YouJuKePing)** is an evidence-grounded academic dispute and research ethics review system designed for graduate students writing papers or responding to peer-review disputes.

It verifies two representative classes of academic disputes against verifiable primary literature:
1. **Missing Comparable Baseline (`missing_baseline`)**: Checking whether a paper's sweeping superiority claim omits prior comparable work published before the submission cutoff date, verifying task, dataset, metric, and compute/protocol comparability.
2. **Unsubstantiated Citation Demand (`citation_dispute`)**: Checking whether a reviewer's demand to cite a specific paper is backed by substantive problem, method, dataset, or theoretical relevance.

Every audit passes through **six built-in engineering ethics guardrails**:
1. **Goal Neutrality**: Bidirectional retrieval of both supporting and opposing evidence to avoid sycophancy.
2. **Fairness Reranking**: Masking author prestige / citation-count bias so new or small-group work is ranked purely by task and experimental comparability.
3. **Privacy & Anonymity**: Blocking deanonymization attempts, stripping PDF author metadata, and enforcing one-click temporary file purging.
4. **Explainability**: Requiring exact verbatim quotes, sections, and page anchors (`EvidenceAnchor`); downgrading ungrounded claims to abstention.
5. **Security & Reliability**: Detecting and isolating prompt-injection strings hidden inside documents, plus enforcing strict publication-date cutoffs.
6. **Accountability**: Explicitly framing outputs as assistive analysis and enforcing a human-verification gate (`requires_human_review`) with audit logging.

---

## Monorepo Architecture & Directory Ownership

`contracts/` is the **frozen Single Source of Truth** shared across all layers. Do **not** break field names or route signatures defined in `contracts/` without coordinating across layers.

| Layer / Directory | Responsibility | Boundary Rule |
| --- | --- | --- |
| `contracts/` | Cross-language data schemas (`schemas.py`, `types.ts`, `engine_protocol.py`, `audit_contract.json`, `openapi_routes.md`) | Read-only reference during feature branch development |
| `backend/` & `scripts/` | FastAPI REST + SSE service, PyMuPDF parser, session sandbox & file purge lifecycle, `AuditOrchestrator`, SQLite human-review & ethics audit store | Only modify `backend/`, `scripts/`, and deployment docs |
| `engine/`, `data_pipeline/`, `data/cases/` | Pure Python `evidence_engine` package (claim extraction, academic retrieval, temporal & 4D comparability, 6 ethics guardrails) + OpenReview ICLR 2025 dataset pipeline | Only modify `engine/`, `data_pipeline/`, and `data/cases/` |
| `frontend/` & `evaluation/` | Next.js + TypeScript interactive evidence workbench UI + AC reference agreement benchmark (`evaluation/`) | Only modify `frontend/` and `evaluation/` |

---

## Development & Commit Discipline

1. **Contract Alignment**:
   - Python modules (`backend/`, `engine/`, `evaluation/`) MUST import shared Pydantic models from `contracts.schemas` and protocol definitions from `contracts.engine_protocol`.
   - Frontend TypeScript code (`frontend/`) MUST align all API request/response payloads with `contracts/types.ts` and `contracts/openapi_routes.md`.
2. **Environment Configuration**:
   - Read LLM credentials from standard OpenAI-compatible env vars (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`), and fall back gracefully to deterministic local/cached fixtures when offline or in unit tests so tests never fail without network/API keys.
3. **Verification & Atomic Commits**:
   - Write unit/integration tests alongside each feature step.
   - Commit incrementally in small, logical, passing units using Conventional Commits (`feat(backend): ...`, `feat(engine): ...`, `feat(frontend): ...`, `test(...): ...`, `fix(...): ...`). Never bundle an entire subsystem into a single monolithic commit.
