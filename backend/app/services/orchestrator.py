"""Orchestrator bridging FastAPI endpoints, session sandbox, and EvidenceEngineProtocol."""

from __future__ import annotations

from datetime import date
import re
from typing import Literal, Optional

from contracts.engine_protocol import EvidenceEngineProtocol, ProgressCallback
from contracts.schemas import AuditRequest, AuditResult
from backend.app.config import BackendConfig
from backend.app.services.fallback_stub_engine import FallbackStubEngine
from backend.app.services.session_sandbox import InvalidSessionIdError, SessionSandbox

CASE_ID_RE = re.compile(r"^case_[A-Za-z0-9_-]+$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class AuditInputError(ValueError):
    """Typed client error mapped to clean 400/404/422 HTTP responses."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


class AuditOrchestrator:
    """Dynamically binds the real `engine` package (or injected engine / fallback stub)."""

    def __init__(
        self,
        config: BackendConfig,
        sandbox: SessionSandbox,
        engine: EvidenceEngineProtocol | None = None,
    ) -> None:
        self.config = config
        self.sandbox = sandbox
        self._injected_engine = engine

    def _build_active_engine(
        self,
    ) -> tuple[EvidenceEngineProtocol, Literal["real", "fallback_stub"], bool, str]:
        if self._injected_engine is not None:
            mode: Literal["real", "fallback_stub"] = (
                "fallback_stub"
                if isinstance(self._injected_engine, FallbackStubEngine)
                else "real"
            )
            return self._injected_engine, mode, False, "injected-engine"

        try:
            from engine import EvidenceAuditEngine
            from engine.config import EngineConfig

            eng_cfg = EngineConfig.from_env(env_file=self.config.env_file)
            real_engine = EvidenceAuditEngine(
                config=eng_cfg,
                cases_dir=self.config.cases_dir,
            )
            if isinstance(real_engine, EvidenceEngineProtocol):
                return real_engine, "real", eng_cfg.online, eng_cfg.model
        except Exception:
            pass

        return FallbackStubEngine(cases_dir=self.config.cases_dir), "fallback_stub", False, "fallback-stub"

    def health_snapshot(self) -> tuple[Literal["real", "fallback_stub"], bool, str]:
        _, mode, online, model_name = self._build_active_engine()
        return mode, online, model_name

    def prepare_request(self, request: AuditRequest) -> AuditRequest:
        """Validate cutoff/case_id and hydrate uploaded session text when needed."""
        cutoff = (request.submission_cutoff_date or "").strip()
        if not ISO_DATE_RE.fullmatch(cutoff):
            raise AuditInputError("投稿截止日期格式应为 YYYY-MM-DD。", status_code=422)
        try:
            date.fromisoformat(cutoff)
        except ValueError as exc:
            raise AuditInputError("投稿截止日期不是合法的日历日期。", status_code=422) from exc

        if request.case_id is not None:
            cid = request.case_id.strip()
            if not CASE_ID_RE.fullmatch(cid):
                raise AuditInputError("无效的演示案例 ID 格式。", status_code=400)
            case_file = self.config.cases_dir / f"{cid}.json"
            if not case_file.is_file():
                raise AuditInputError(f"未找到指定的公开演示案例：{cid}", status_code=404)

        updates: dict = {}
        if request.session_id:
            try:
                stored = self.sandbox.load_session(request.session_id)
            except InvalidSessionIdError as exc:
                raise AuditInputError(str(exc), status_code=400) from exc
            if stored is not None:
                if not (request.paper_text and request.paper_text.strip()):
                    updates["paper_text"] = stored.extracted_text
                if not (request.paper_title and request.paper_title.strip()):
                    updates["paper_title"] = stored.paper_title
                if request.review_text is None and stored.review_text:
                    updates["review_text"] = stored.review_text

        hydrated = request.model_copy(update=updates) if updates else request

        has_case = bool(hydrated.case_id and hydrated.case_id.strip())
        has_paper = bool(hydrated.paper_text and hydrated.paper_text.strip())
        has_review = bool(hydrated.review_text and hydrated.review_text.strip())
        if not has_case and not has_paper and not has_review:
            raise AuditInputError(
                "请提供论文正文、审稿意见文本，或选择一个预置公开演示案例后再启动核查。",
                status_code=422,
            )

        return hydrated

    def run_audit(
        self,
        request: AuditRequest,
        on_progress: Optional[ProgressCallback] = None,
    ) -> AuditResult:
        hydrated = self.prepare_request(request)
        engine_instance, _, _, _ = self._build_active_engine()
        try:
            return engine_instance.run_audit(hydrated, on_progress=on_progress)
        except AuditInputError:
            raise
        except ValueError as exc:
            msg = str(exc)
            status = 404 if "找不到" in msg else 400
            raise AuditInputError(msg, status_code=status) from exc
