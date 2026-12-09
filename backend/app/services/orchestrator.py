"""Orchestrator bridging FastAPI endpoints, session sandbox, and EvidenceEngineProtocol."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
import re
import secrets
from typing import Literal, Optional

from contracts.engine_protocol import EvidenceEngineProtocol, ProgressCallback
from contracts.schemas import AuditRequest, AuditResult
from backend.app.config import BackendConfig
from backend.app.services.case_catalog import CaseCatalogError, resolve_preset_case
from backend.app.services.fallback_stub_engine import FallbackStubEngine
from backend.app.services.session_sandbox import (
    InvalidSessionIdError,
    SessionOwnershipError,
    SessionSandbox,
)

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class AuditInputError(ValueError):
    """Typed client error mapped to clean 400/403/404/422 HTTP responses."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class PreparedAuditPlan:
    engine_request: AuditRequest
    public_case_id: str | None
    hydrated_from_stripped_upload: bool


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
        *,
        thinking_mode: Literal["disabled"] | None = None,
    ) -> tuple[EvidenceEngineProtocol, Literal["real", "fallback_stub"], bool, str]:
        if self._injected_engine is not None:
            injected = self._injected_engine
            if thinking_mode is not None and not isinstance(injected, FallbackStubEngine):
                from engine import EvidenceAuditEngine

                if not isinstance(injected, EvidenceAuditEngine):
                    raise AuditInputError("当前引擎不支持请求级关闭思考。", status_code=422)
                injected = EvidenceAuditEngine(
                    config=replace(injected.config, thinking_mode=thinking_mode),
                    transport=injected.client.transport,
                    cases_dir=injected.cases_dir,
                )
            mode: Literal["real", "fallback_stub"] = (
                "fallback_stub" if isinstance(injected, FallbackStubEngine) else "real"
            )
            return injected, mode, False, "injected-engine"

        try:
            from engine import EvidenceAuditEngine
            from engine.config import EngineConfig

            eng_cfg = EngineConfig.from_env(env_file=self.config.env_file)
            if thinking_mode is not None:
                eng_cfg = replace(eng_cfg, thinking_mode=thinking_mode)
            real_engine = EvidenceAuditEngine(
                config=eng_cfg,
                cases_dir=self.config.cases_dir,
            )
            if isinstance(real_engine, EvidenceEngineProtocol):
                return real_engine, "real", eng_cfg.online, eng_cfg.model
        except Exception:
            pass

        return (
            FallbackStubEngine(cases_dir=self.config.cases_dir),
            "fallback_stub",
            False,
            "fallback-stub",
        )

    def health_snapshot(self) -> tuple[Literal["real", "fallback_stub"], bool, str]:
        _, mode, online, model_name = self._build_active_engine()
        return mode, online, model_name

    def prepare_plan(
        self,
        request: AuditRequest,
        *,
        requester_owner_hash: str | None = None,
        known_session_owner: str | None = None,
    ) -> PreparedAuditPlan:
        """Validate inputs, enforce session ownership, and hydrate preset/upload payloads."""
        cutoff_explicit = "submission_cutoff_date" in request.model_fields_set
        cutoff = (request.submission_cutoff_date or "").strip()
        if not ISO_DATE_RE.fullmatch(cutoff):
            raise AuditInputError("投稿截止日期格式应为 YYYY-MM-DD。", status_code=422)
        try:
            date.fromisoformat(cutoff)
        except ValueError as exc:
            raise AuditInputError("投稿截止日期不是合法的日历日期。", status_code=422) from exc

        _, active_mode, _, _ = self._build_active_engine()
        updates: dict = {}
        if cutoff_explicit and request.submission_cutoff_date != cutoff:
            updates["submission_cutoff_date"] = cutoff

        public_case_id: str | None = None

        if request.case_id is not None:
            cid = request.case_id.strip()
            try:
                resolved_case = resolve_preset_case(self.config.cases_dir, cid)
            except CaseCatalogError as exc:
                raise AuditInputError(str(exc), status_code=exc.status_code) from exc

            public_case_id = resolved_case.detail.case_id
            if resolved_case.on_disk and active_mode == "real":
                if request.case_id != cid:
                    updates["case_id"] = cid
            else:
                # Hydrate preset material directly when case is in-memory or engine is fallback_stub
                updates["case_id"] = cid if resolved_case.on_disk else None
                if not (request.paper_title and request.paper_title.strip()):
                    updates["paper_title"] = resolved_case.detail.title
                if request.paper_text is None:
                    updates["paper_text"] = resolved_case.detail.paper_excerpt
                if request.review_text is None:
                    updates["review_text"] = resolved_case.detail.review_excerpt
                if not cutoff_explicit:
                    updates["submission_cutoff_date"] = (
                        resolved_case.detail.submission_cutoff_date
                    )

        hydrated_from_stripped_upload = False
        if request.session_id:
            cleaned_sid = request.session_id.strip()
            if request.session_id != cleaned_sid:
                updates["session_id"] = cleaned_sid
            if (
                known_session_owner
                and requester_owner_hash is not None
                and known_session_owner != requester_owner_hash
            ):
                raise AuditInputError("无权使用其他客户端的会话标识执行核查。", status_code=403)
            try:
                stored = self.sandbox.load_session(
                    cleaned_sid,
                    requester_owner_hash=requester_owner_hash,
                )
            except InvalidSessionIdError as exc:
                raise AuditInputError(str(exc), status_code=400) from exc
            except SessionOwnershipError as exc:
                raise AuditInputError(str(exc), status_code=403) from exc

            if stored is not None:
                used_uploaded_doc = False
                if not (request.paper_text and request.paper_text.strip()) and not public_case_id:
                    updates["paper_text"] = stored.extracted_text
                    used_uploaded_doc = True
                elif request.paper_text == stored.extracted_text:
                    used_uploaded_doc = True
                if not (request.paper_title and request.paper_title.strip()) and not public_case_id:
                    updates["paper_title"] = stored.paper_title
                if request.review_text is None and stored.review_text and not public_case_id:
                    updates["review_text"] = stored.review_text
                if used_uploaded_doc and stored.metadata_stripped:
                    hydrated_from_stripped_upload = True
            elif known_session_owner is None and requester_owner_hash is not None:
                updates["session_id"] = f"sess_{secrets.token_hex(16)}"

        # Build hydrated AuditRequest while preserving omitted submission_cutoff_date field-set semantics
        payload_dict = request.model_dump(exclude_unset=True)
        for key, val in updates.items():
            payload_dict[key] = val
        hydrated = AuditRequest(**payload_dict)

        has_case = bool(hydrated.case_id and hydrated.case_id.strip())
        has_paper = bool(hydrated.paper_text and hydrated.paper_text.strip())
        has_review = bool(hydrated.review_text and hydrated.review_text.strip())
        if not has_case and not has_paper and not has_review:
            raise AuditInputError(
                "请提供论文正文、审稿意见文本，或选择一个预置公开演示案例后再启动核查。",
                status_code=422,
            )

        return PreparedAuditPlan(
            engine_request=hydrated,
            public_case_id=public_case_id,
            hydrated_from_stripped_upload=hydrated_from_stripped_upload,
        )

    def prepare_request(
        self,
        request: AuditRequest,
        *,
        requester_owner_hash: str | None = None,
        known_session_owner: str | None = None,
    ) -> AuditRequest:
        return self.prepare_plan(
            request,
            requester_owner_hash=requester_owner_hash,
            known_session_owner=known_session_owner,
        ).engine_request

    def execute_plan(
        self,
        plan: PreparedAuditPlan,
        on_progress: Optional[ProgressCallback] = None,
        *,
        thinking_mode: Literal["disabled"] | None = None,
    ) -> AuditResult:
        engine_instance, _, _, _ = self._build_active_engine(thinking_mode=thinking_mode)
        try:
            result = engine_instance.run_audit(
                plan.engine_request, on_progress=on_progress
            )
        except AuditInputError:
            raise
        except ValueError as exc:
            msg = str(exc)
            status = 404 if "找不到" in msg else 400
            raise AuditInputError(msg, status_code=status) from exc

        result_updates: dict = {}
        if plan.public_case_id and result.case_id != plan.public_case_id:
            result_updates["case_id"] = plan.public_case_id

        if (
            plan.hydrated_from_stripped_upload
            and not result.ethics_report.privacy.metadata_stripped
        ):
            priv = result.ethics_report.privacy
            note = "上传 PDF 已在会话沙箱完成文档与 XMP 隐私元数据剥离。"
            updated_notes = list(priv.notes)
            if note not in updated_notes:
                updated_notes.append(note)
            updated_privacy = priv.model_copy(
                update={"metadata_stripped": True, "notes": updated_notes}
            )
            result_updates["ethics_report"] = result.ethics_report.model_copy(
                update={"privacy": updated_privacy}
            )

        return result.model_copy(update=result_updates) if result_updates else result

    def run_audit(
        self,
        request: AuditRequest,
        on_progress: Optional[ProgressCallback] = None,
        *,
        requester_owner_hash: str | None = None,
        known_session_owner: str | None = None,
    ) -> AuditResult:
        plan = self.prepare_plan(
            request,
            requester_owner_hash=requester_owner_hash,
            known_session_owner=known_session_owner,
        )
        return self.execute_plan(plan, on_progress=on_progress)
