"""Runtime configuration for the YouJuKePing FastAPI backend."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:3001",
    "http://127.0.0.1:3001",
)


def _resolve_path(raw: str, default: Path) -> Path:
    value = raw.strip()
    if not value:
        return default
    candidate = Path(value)
    if not candidate.is_absolute():
        return (ROOT / candidate).resolve()
    return candidate.resolve()


@dataclass(frozen=True)
class BackendConfig:
    host: str = "127.0.0.1"
    port: int = 8000
    runtime_sandbox_dir: Path = ROOT / "backend" / ".runtime"
    audit_db_path: Path = ROOT / "backend" / ".runtime" / "audit_logs.db"
    cases_dir: Path = ROOT / "data" / "cases"
    eval_summary_path: Path = ROOT / "evaluation" / "results" / "benchmark_summary.json"
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    max_upload_bytes: int = 50 * 1024 * 1024
    env_file: Path = ROOT / ".env"

    @classmethod
    def from_env(cls, env_file: Path = ROOT / ".env") -> "BackendConfig":
        file_values = dotenv_values(env_file) if env_file.is_file() else {}
        env = {**file_values, **os.environ}

        raw_port = (env.get("BACKEND_PORT") or "8000").strip()
        try:
            port = int(raw_port)
        except ValueError:
            port = 8000

        raw_max_bytes = (env.get("BACKEND_MAX_UPLOAD_BYTES") or "").strip()
        try:
            max_upload_bytes = max(1024, int(raw_max_bytes)) if raw_max_bytes else 50 * 1024 * 1024
        except ValueError:
            max_upload_bytes = 50 * 1024 * 1024

        raw_origins = (env.get("BACKEND_CORS_ORIGINS") or "").strip()
        if raw_origins:
            origins = tuple(item.strip() for item in raw_origins.split(",") if item.strip())
        else:
            origins = DEFAULT_CORS_ORIGINS

        sandbox_default = (ROOT / "backend" / ".runtime").resolve()
        sandbox_dir = _resolve_path(env.get("RUNTIME_SANDBOX_DIR") or "", sandbox_default)
        db_default = (sandbox_dir / "audit_logs.db").resolve()
        db_path = _resolve_path(env.get("AUDIT_DB_PATH") or "", db_default)

        return cls(
            host=(env.get("BACKEND_HOST") or "127.0.0.1").strip() or "127.0.0.1",
            port=port,
            runtime_sandbox_dir=sandbox_dir,
            audit_db_path=db_path,
            cases_dir=(ROOT / "data" / "cases").resolve(),
            eval_summary_path=(ROOT / "evaluation" / "results" / "benchmark_summary.json").resolve(),
            cors_origins=origins or DEFAULT_CORS_ORIGINS,
            max_upload_bytes=max_upload_bytes,
            env_file=env_file,
        )
