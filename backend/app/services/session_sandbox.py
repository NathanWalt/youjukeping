"""Isolated temporary session sandbox with owner-only permissions and atomic rollback."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import threading

from contracts.schemas import SessionPurgeResponse
from backend.app.services.pdf_parser import ParsedPdfDocument

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,127}$")


class InvalidSessionIdError(ValueError):
    """Raised when a session_id fails strict identifier or path-containment checks."""


class SessionOwnershipError(PermissionError):
    """Raised when a client attempts to read or purge a session owned by another client."""


@dataclass(frozen=True)
class StoredSessionData:
    session_id: str
    owner_hash: str
    paper_title: str
    page_count: int
    extracted_text: str
    review_text: str
    metadata_stripped: bool
    created_at: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _mkdir_private_if_new(path: Path) -> None:
    existed = path.exists()
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not existed:
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass


def _write_private_bytes(path: Path, data: bytes) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
    except AttributeError:
        os.chmod(path, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


class SessionSandbox:
    """Manages per-session temporary upload directories (0700/0600) and owner-verified purging."""

    def __init__(self, runtime_root: Path) -> None:
        self.runtime_root = runtime_root.resolve()
        self.sessions_root = (self.runtime_root / "sessions").resolve()
        self._lock = threading.RLock()
        self._owner_tombstones: dict[str, str] = {}
        _mkdir_private_if_new(self.runtime_root)
        _mkdir_private_if_new(self.sessions_root)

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
        *,
        owner_hash: str = "",
        session_id: str | None = None,
    ) -> StoredSessionData:
        sid = session_id or f"sess_{secrets.token_hex(16)}"
        session_dir = self._resolve_session_dir(sid)

        with self._lock:
            created_new_dir = not session_dir.exists()
            _mkdir_private_if_new(session_dir)
            try:
                os.chmod(session_dir, 0o700)
            except OSError:
                pass

            try:
                created_at = _utc_now_iso()
                sanitized_pdf_path = session_dir / "sanitized_document.pdf"
                _write_private_bytes(sanitized_pdf_path, parsed.sanitized_pdf_bytes)

                meta_payload = {
                    "session_id": sid,
                    "owner_hash": owner_hash,
                    "paper_title": parsed.paper_title,
                    "page_count": parsed.page_count,
                    "extracted_text": parsed.extracted_text,
                    "review_text": review_text,
                    "metadata_stripped": parsed.metadata_stripped,
                    "created_at": created_at,
                }
                meta_path = session_dir / "session_payload.json"
                _write_private_bytes(
                    meta_path,
                    json.dumps(meta_payload, ensure_ascii=False, indent=2).encode("utf-8"),
                )
                if owner_hash:
                    self._owner_tombstones[sid] = owner_hash
            except Exception:
                if created_new_dir:
                    shutil.rmtree(session_dir, ignore_errors=True)
                self._owner_tombstones.pop(sid, None)
                raise

        return StoredSessionData(
            session_id=sid,
            owner_hash=owner_hash,
            paper_title=parsed.paper_title,
            page_count=parsed.page_count,
            extracted_text=parsed.extracted_text,
            review_text=review_text,
            metadata_stripped=parsed.metadata_stripped,
            created_at=created_at,
        )

    def load_session(
        self,
        session_id: str,
        *,
        requester_owner_hash: str | None = None,
    ) -> StoredSessionData | None:
        session_dir = self._resolve_session_dir(session_id)
        meta_path = session_dir / "session_payload.json"
        with self._lock:
            if not meta_path.is_file():
                recorded_owner = self._owner_tombstones.get(session_id.strip())
                if (
                    recorded_owner
                    and requester_owner_hash is not None
                    and recorded_owner != requester_owner_hash
                ):
                    raise SessionOwnershipError("无权访问其他客户端的会话资源。")
                return None

            raw = json.loads(meta_path.read_text(encoding="utf-8"))
            stored_owner = str(raw.get("owner_hash") or "")
            if (
                stored_owner
                and requester_owner_hash is not None
                and stored_owner != requester_owner_hash
            ):
                raise SessionOwnershipError("无权访问其他客户端上传的会话材料。")

            return StoredSessionData(
                session_id=str(raw["session_id"]),
                owner_hash=stored_owner,
                paper_title=str(raw["paper_title"]),
                page_count=int(raw["page_count"]),
                extracted_text=str(raw["extracted_text"]),
                review_text=str(raw.get("review_text") or ""),
                metadata_stripped=bool(raw.get("metadata_stripped", True)),
                created_at=str(raw["created_at"]),
            )

    def purge_session(
        self,
        session_id: str,
        *,
        requester_owner_hash: str | None = None,
        known_owner_hash: str | None = None,
        force: bool = False,
    ) -> SessionPurgeResponse:
        cleaned = (session_id or "").strip()
        session_dir = self._resolve_session_dir(cleaned)

        with self._lock:
            if not force and requester_owner_hash is not None:
                effective_owner = known_owner_hash or self._owner_tombstones.get(cleaned) or ""
                meta_path = session_dir / "session_payload.json"
                if meta_path.is_file():
                    try:
                        raw = json.loads(meta_path.read_text(encoding="utf-8"))
                        effective_owner = str(raw.get("owner_hash") or effective_owner)
                    except FileNotFoundError:
                        pass
                if effective_owner and effective_owner != requester_owner_hash:
                    raise SessionOwnershipError("无权清理其他客户端的会话文件。")

            if force:
                self._owner_tombstones.pop(cleaned, None)

            purged_count = 0
            if session_dir.exists():
                try:
                    purged_count = sum(
                        1 for item in session_dir.rglob("*") if item.is_file()
                    )
                except FileNotFoundError:
                    purged_count = 0
                try:
                    shutil.rmtree(session_dir)
                except FileNotFoundError:
                    purged_count = 0

        purged_at = _utc_now_iso()
        if purged_count > 0:
            msg = f"已物理销毁本次会话下的 {purged_count} 个临时缓存文件。"
        else:
            msg = "当前会话无驻留磁盘的临时上传文件，已完成清理确认。"

        return SessionPurgeResponse(
            session_id=cleaned,
            purged_files_count=purged_count,
            purged_at=purged_at,
            message=msg,
        )
