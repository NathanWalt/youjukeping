"""FastAPI application factory, security/CORS middlewares, error handlers, and health endpoint."""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from contracts.engine_protocol import EvidenceEngineProtocol
from backend.app.api.audit import router as audit_router
from backend.app.api.cases_and_eval import router as cases_and_eval_router
from backend.app.api.reviews import router as reviews_router
from backend.app.api.sessions import router as sessions_router
from backend.app.config import BackendConfig
from backend.app.security import SecurityAndBodyLimitASGIMiddleware
from backend.app.services.orchestrator import AuditOrchestrator
from backend.app.services.session_sandbox import SessionSandbox
from backend.app.storage.audit_store import AuditStore

VERSION = "0.1.0"


def _probe_engine_status(env_file) -> tuple[Literal["real", "fallback_stub"], bool, str]:
    try:
        from engine import EvidenceAuditEngine
        from engine.config import EngineConfig

        eng_cfg = EngineConfig.from_env(env_file=env_file)
        instance = EvidenceAuditEngine(config=eng_cfg)
        if isinstance(instance, EvidenceEngineProtocol):
            return "real", eng_cfg.online, eng_cfg.model
    except Exception:
        pass
    return "fallback_stub", False, "fallback-stub"


def create_app(
    config: BackendConfig | None = None,
    engine: EvidenceEngineProtocol | None = None,
) -> FastAPI:
    cfg = config or BackendConfig.from_env()
    app = FastAPI(
        title="YouJuKePing Backend API",
        description="有据可评：面向学术论文与审稿争议的证据核查与伦理评议系统后端服务",
        version=VERSION,
    )
    app.state.config = cfg
    app.state.sandbox = SessionSandbox(cfg.runtime_sandbox_dir)
    app.state.audit_store = AuditStore(cfg.audit_db_path)
    app.state.orchestrator = AuditOrchestrator(
        config=cfg,
        sandbox=app.state.sandbox,
        engine=engine,
    )

    # Inner middleware: pre-spool upload byte limit & owner identity cookie minting
    app.add_middleware(
        SecurityAndBodyLimitASGIMiddleware,
        max_upload_bytes=cfg.max_upload_bytes,
    )
    # Outermost middleware: CORS headers (covers early 413/403 responses as well)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Audit-Mode"],
    )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else jsonable_encoder(exc.detail)
        message = detail if isinstance(detail, str) else str(detail)
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": detail, "message": message},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_errors = jsonable_encoder(exc.errors())
        return JSONResponse(
            status_code=422,
            content={
                "detail": safe_errors,
                "message": "请求参数不符合数据契约。",
            },
        )

    @app.get("/api/v1/health")
    async def get_health(request: Request) -> dict:
        active_cfg: BackendConfig = request.app.state.config
        orchestrator = getattr(request.app.state, "orchestrator", None)
        if orchestrator is not None:
            engine_mode, llm_online, llm_model = orchestrator.health_snapshot()
        else:
            engine_mode, llm_online, llm_model = _probe_engine_status(active_cfg.env_file)
        return {
            "status": "ok",
            "engine_mode": engine_mode,
            "version": VERSION,
            "llm_online": llm_online,
            "llm_model": llm_model,
        }

    app.include_router(sessions_router)
    app.include_router(audit_router)
    app.include_router(reviews_router)
    app.include_router(cases_and_eval_router)
    return app


app = create_app()
