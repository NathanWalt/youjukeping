"""Isolated temporary session sandbox and physical file purge lifecycle."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
from uuid import uuid4

from contracts.schemas import SessionPurgeResponse
from backend.app.services.pdf_parser import ParsedPdfDocument

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,127}$")


class InvalidSessionIdError(ValueError):
    """Raised when a session_id fails strict identifier or path-containment checks."""


@dataclass(frozen=True)
class StoredSessionData:
    session_id: str
    paper_title: str
    page_count: int
    extracted_text: str
    review_text: str
    metadata_stripped: bool
    created_at: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SessionSandbox:
    """Manages per-session temporary upload directories and one-click physical purging."""

    def __init__(self, runtime_root: Path) -> None:
        self.runtime_root = runtime_root.resolve()
        self.sessions_root = (self.runtime_root / "sessions").resolve()
        self.sessions_root.mkdir(parents=True, exist_ok=True)

    def _resolve_session_dir(self, session_id: str) -> Path:
        cleaned = (session_id or "").strip()
        if not SESSION_ID_RE.fullmatch(cleaned):
            raise InvalidSessionIdError("无效的会话标识格式。")
        target = (self.sessions_root / cleaned).resolve()
        if target.parent != self.sessions_root:
            raise InvalidSessionIdError("检测到非法会话路径访问。")
        return target

    def create_upload_session(
        self,
        parsed: ParsedPdfDocument,
        review_text: str = "",
        session_id: str | None = None,
    ) -> StoredSessionData:
        sid = session_id or f"sess_{uuid4().hex}"
        session_dir = self._resolve_session_dir(sid)
        session_dir.mkdir(parents=True, exist_ok=True)

        created_at = _utc_now_iso()
        sanitized_pdf_path = session_dir / "sanitized_document.pdf"
        sanitized_pdf_path.write_bytes(parsed.sanitized_pdf_bytes)

        meta_payload = {
            "session_id": sid,
            "paper_title": parsed.paper_title,
            "page_count": parsed.page_count,
            "extracted_text": parsed.extracted_text,
            "review_text": review_text,
            "metadata_stripped": parsed.metadata_stripped,
            "stripped_fields": list(parsed.stripped_fields),
            "created_at": created_at,
        }
        meta_path = session_dir / "session_payload.json"
        meta_path.write_text(
            json.dumps(meta_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        return StoredSessionData(
            session_id=sid,
            paper_title=parsed.paper_title,
            page_count=parsed.page_count,
            extracted_text=parsed.extracted_text,
            review_text=review_text,
            metadata_stripped=parsed.metadata_stripped,
            created_at=created_at,
        )

    def load_session(self, session_id: str) -> StoredSessionData | None:
        session_dir = self._resolve_session_dir(session_id)
        meta_path = session_dir / "session_payload.json"
        if not meta_path.is_file():
            return None
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
        return StoredSessionData(
            session_id=str(raw["session_id"]),
            paper_title=str(raw["paper_title"]),
            page_count=int(raw["page_count"]),
            extracted_text=str(raw["extracted_text"]),
            review_text=str(raw.get("review_text") or ""),
            metadata_stripped=bool(raw.get("metadata_stripped", True)),
            created_at=str(raw["created_at"]),
        )

    def purge_session(self, session_id: str) -> SessionPurgeResponse:
        cleaned = (session_id or "").strip()
        session_dir = self._resolve_session_dir(cleaned)
        purged_count = 0
        if session_dir.exists():
            purged_count = sum(1 for item in session_dir.rglob("*") if item.is_file())
            shutil.rmtree(session_dir, ignore_errors=False)

        purged_at = _utc_now_iso()
        if purged_count > 0:
            msg = f"已物理销毁会话 {cleaned} 下的 {purged_count} 个临时缓存文件。"
        else:
            msg = f"会话 {cleaned} 当前无驻留磁盘的临时上传文件，已完成清理确认。"

        return SessionPurgeResponse(
            session_id=cleaned,
            purged_files_count=purged_count,
            purged_at=purged_at,
            message=msg,
        )
