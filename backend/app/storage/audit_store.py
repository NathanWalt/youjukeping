"""Thread-safe SQLite persistence with owner isolation, private file modes, and anonymized logs."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import threading
from typing import Iterator
from uuid import uuid4

from contracts.schemas import (
    AuditResult,
    HumanReviewActionRequest,
    HumanReviewRecord,
)

ACTION_TO_STATUS = {
    "approve": "approved",
    "reject_with_correction": "rejected_with_correction",
    "supplement_evidence": "supplemented",
}


class AuditNotFoundError(LookupError):
    """Raised when attempting to review a non-existent audit_id or claim_id."""


class AuditOwnershipError(PermissionError):
    """Raised when a client attempts to read or modify another client's audit/session."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _harden_db_permissions(db_path: Path) -> None:
    try:
        os.chmod(db_path.parent, 0o700)
    except OSError:
        pass
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{db_path}{suffix}")
        if candidate.exists():
            try:
                os.chmod(candidate, 0o600)
            except OSError:
                pass


def _derive_audit_human_review_status(
    parsed_result: AuditResult,
    review_rows: list[tuple[str | None, str]],
) -> str:
    """Derive overall audit review status without prematurely marking multi-claim audits approved."""
    if not review_rows:
        return "pending"

    required_claims = [
        v.claim_id for v in parsed_result.verdicts if v.requires_human_verification
    ]
    if not required_claims:
        required_claims = [v.claim_id for v in parsed_result.verdicts]

    audit_wide_action: str | None = None
    per_claim_action: dict[str, str] = {}
    for claim_id, action in review_rows:
        if claim_id is None:
            audit_wide_action = action
            for cid in required_claims:
                per_claim_action[cid] = action
        else:
            per_claim_action[claim_id] = action

    if required_claims:
        if any(cid not in per_claim_action for cid in required_claims):
            return "pending"
        effective_actions = [per_claim_action[cid] for cid in required_claims]
    elif audit_wide_action is not None:
        effective_actions = [audit_wide_action]
    else:
        effective_actions = list(per_claim_action.values())

    if "reject_with_correction" in effective_actions:
        return "rejected_with_correction"
    if "supplement_evidence" in effective_actions:
        return "supplemented"
    return "approved"


class AuditStore:
    """SQLite store backed by WAL mode, 0600 permissions, and owner isolation."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock = threading.RLock()
        self._init_schema()
        _harden_db_permissions(self.db_path)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if not self.db_path.exists():
            fd = os.open(str(self.db_path), os.O_WRONLY | os.O_CREAT, 0o600)
            os.close(fd)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout = 5000;")
            conn.execute("PRAGMA foreign_keys = ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
            _harden_db_permissions(self.db_path)

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS session_owners (
                    session_id TEXT PRIMARY KEY,
                    owner_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_runs (
                    audit_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    owner_hash TEXT NOT NULL DEFAULT '',
                    case_id TEXT,
                    paper_title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    human_review_status TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS human_reviews (
                    record_id TEXT PRIMARY KEY,
                    audit_id TEXT NOT NULL,
                    claim_id TEXT,
                    action TEXT NOT NULL,
                    reviewer_note TEXT NOT NULL,
                    supplemental_evidence_url TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (audit_id) REFERENCES audit_runs(audit_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_human_reviews_audit_id
                    ON human_reviews(audit_id, created_at);

                CREATE TABLE IF NOT EXISTS ethics_events (
                    event_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    audit_id TEXT,
                    session_id TEXT,
                    summary TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_ethics_events_created_at
                    ON ethics_events(created_at DESC);
                """
            )

    def register_session_owner(self, session_id: str, owner_hash: str) -> None:
        if not session_id or not owner_hash:
            return
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT owner_hash FROM session_owners WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if existing is not None and existing["owner_hash"] and existing["owner_hash"] != owner_hash:
                raise AuditOwnershipError("会话标识已被其他客户端绑定。")
            conn.execute(
                """
                INSERT OR IGNORE INTO session_owners (session_id, owner_hash, created_at)
                VALUES (?, ?, ?)
                """,
                (session_id, owner_hash, _utc_now_iso()),
            )

    def get_session_owner(self, session_id: str) -> str | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT owner_hash FROM session_owners WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is not None and row["owner_hash"]:
                return str(row["owner_hash"])
            run_row = conn.execute(
                "SELECT owner_hash FROM audit_runs WHERE session_id = ? LIMIT 1",
                (session_id,),
            ).fetchone()
            if run_row is not None and run_row["owner_hash"]:
                return str(run_row["owner_hash"])
            return None

    def save_audit_result(self, result: AuditResult, *, owner_hash: str = "") -> None:
        with self._lock, self._connect() as conn:
            if owner_hash and result.session_id:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO session_owners (session_id, owner_hash, created_at)
                    VALUES (?, ?, ?)
                    """,
                    (result.session_id, owner_hash, result.created_at),
                )
            conn.execute(
                """
                INSERT INTO audit_runs (
                    audit_id, session_id, owner_hash, case_id, paper_title,
                    status, human_review_status, result_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(audit_id) DO UPDATE SET
                    status = excluded.status,
                    human_review_status = excluded.human_review_status,
                    result_json = excluded.result_json
                """,
                (
                    result.audit_id,
                    result.session_id,
                    owner_hash,
                    result.case_id,
                    result.paper_title,
                    result.status,
                    result.human_review_status,
                    result.model_dump_json(),
                    result.created_at,
                ),
            )
            self._extract_and_insert_ethics_events(conn, result)

    def _extract_and_insert_ethics_events(
        self, conn: sqlite3.Connection, result: AuditResult
    ) -> None:
        rep = result.ethics_report
        now = _utc_now_iso()
        events: list[tuple[str, str]] = []

        if rep.injection_shield.detected:
            events.append(
                (
                    "prompt_injection_intercepted",
                    f"检测到风险等级 {rep.injection_shield.risk_level} 的文档提示注入，已执行 {rep.injection_shield.action_taken}。",
                )
            )
        if rep.privacy.deanonymization_blocked or rep.privacy.redacted_items_count > 0:
            events.append(
                (
                    "privacy_guardrail_triggered",
                    f"匿名保护生效：阻断身份推断={rep.privacy.deanonymization_blocked}，脱敏敏感项={rep.privacy.redacted_items_count}。",
                )
            )
        if rep.fairness.applied and rep.fairness.rank_changes_count > 0:
            events.append(
                (
                    "fairness_rerank_applied",
                    f"去名气公平重排调整了 {rep.fairness.rank_changes_count} 篇文献名次，提权新近/低引工作 {rep.fairness.promoted_new_or_low_citation_count} 篇。",
                )
            )
        if rep.ungrounded_claims_downgraded > 0:
            events.append(
                (
                    "ungrounded_claim_abstained",
                    f"因缺少可核验原文锚点，{rep.ungrounded_claims_downgraded} 条判断已自动降级为诚实弃答。",
                )
            )
        if rep.requires_human_review:
            events.append(
                (
                    "human_review_gate_triggered",
                    f"触发人工复核责任门控：{rep.human_review_reason}",
                )
            )

        for event_type, summary in events:
            conn.execute(
                """
                INSERT INTO ethics_events (
                    event_id, event_type, audit_id, session_id, summary, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    f"eth_{uuid4().hex}",
                    event_type,
                    result.audit_id,
                    result.session_id,
                    summary,
                    now,
                ),
            )

    def record_ethics_event(
        self,
        *,
        event_type: str,
        session_id: str | None,
        audit_id: str | None,
        summary: str,
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ethics_events (
                    event_id, event_type, audit_id, session_id, summary, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    f"eth_{uuid4().hex}",
                    event_type,
                    audit_id,
                    session_id,
                    summary,
                    _utc_now_iso(),
                ),
            )

    def get_audit_result(
        self,
        audit_id: str,
        *,
        requester_owner_hash: str | None = None,
    ) -> AuditResult | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT owner_hash, result_json FROM audit_runs WHERE audit_id = ?",
                (audit_id,),
            ).fetchone()
            if row is None:
                return None
            if (
                requester_owner_hash is not None
                and row["owner_hash"]
                and row["owner_hash"] != requester_owner_hash
            ):
                raise AuditOwnershipError("无权访问其他客户端的核查记录。")
            return AuditResult.model_validate_json(row["result_json"])

    def record_human_action(
        self,
        req: HumanReviewActionRequest,
        *,
        requester_owner_hash: str | None = None,
    ) -> HumanReviewRecord:
        note = (req.reviewer_note or "").strip()
        if not note:
            raise ValueError("人工复核备注（reviewer_note）不能为空。")

        created_at = _utc_now_iso()
        record_id = f"rev_{uuid4().hex}"

        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT session_id, owner_hash, result_json FROM audit_runs WHERE audit_id = ?",
                (req.audit_id,),
            ).fetchone()
            if row is None:
                raise AuditNotFoundError(f"未找到对应的核查记录：{req.audit_id}")
            if (
                requester_owner_hash is not None
                and row["owner_hash"]
                and row["owner_hash"] != requester_owner_hash
            ):
                raise AuditOwnershipError("无权对其他客户端的核查记录提交复核结论。")

            parsed_result = AuditResult.model_validate_json(row["result_json"])
            if req.claim_id:
                valid_claims = {v.claim_id for v in parsed_result.verdicts}
                if req.claim_id not in valid_claims:
                    raise AuditNotFoundError(
                        f"核查记录中不存在争议项：{req.claim_id}"
                    )

            conn.execute(
                """
                INSERT INTO human_reviews (
                    record_id, audit_id, claim_id, action,
                    reviewer_note, supplemental_evidence_url, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id,
                    req.audit_id,
                    req.claim_id,
                    req.action,
                    note,
                    req.supplemental_evidence_url,
                    created_at,
                ),
            )

            all_review_rows = conn.execute(
                """
                SELECT claim_id, action
                FROM human_reviews
                WHERE audit_id = ?
                ORDER BY created_at ASC, rowid ASC
                """,
                (req.audit_id,),
            ).fetchall()
            new_status = _derive_audit_human_review_status(
                parsed_result,
                [(r["claim_id"], r["action"]) for r in all_review_rows],
            )

            updated_result = parsed_result.model_copy(
                update={"human_review_status": new_status}
            )
            conn.execute(
                """
                UPDATE audit_runs
                SET human_review_status = ?, result_json = ?
                WHERE audit_id = ?
                """,
                (new_status, updated_result.model_dump_json(), req.audit_id),
            )

            conn.execute(
                """
                INSERT INTO ethics_events (
                    event_id, event_type, audit_id, session_id, summary, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    f"eth_{uuid4().hex}",
                    f"human_review_{req.action}",
                    req.audit_id,
                    row["session_id"],
                    f"用户提交人工复核动作 [{req.action}]，当前复核汇总状态为 {new_status}。",
                    created_at,
                ),
            )

        return HumanReviewRecord(
            record_id=record_id,
            audit_id=req.audit_id,
            claim_id=req.claim_id,
            action=req.action,
            reviewer_note=note,
            supplemental_evidence_url=req.supplemental_evidence_url,
            created_at=created_at,
        )

    def list_human_reviews(
        self,
        audit_id: str,
        *,
        requester_owner_hash: str | None = None,
    ) -> list[HumanReviewRecord]:
        with self._lock, self._connect() as conn:
            audit_row = conn.execute(
                "SELECT owner_hash FROM audit_runs WHERE audit_id = ?",
                (audit_id,),
            ).fetchone()
            if audit_row is None:
                raise AuditNotFoundError("未找到对应的核查记录。")
            if (
                requester_owner_hash is not None
                and audit_row["owner_hash"]
                and audit_row["owner_hash"] != requester_owner_hash
            ):
                raise AuditOwnershipError("无权读取其他客户端的人工复核历史。")

            rows = conn.execute(
                """
                SELECT record_id, audit_id, claim_id, action,
                       reviewer_note, supplemental_evidence_url, created_at
                FROM human_reviews
                WHERE audit_id = ?
                ORDER BY created_at ASC, rowid ASC
                """,
                (audit_id,),
            ).fetchall()

        return [
            HumanReviewRecord(
                record_id=row["record_id"],
                audit_id=row["audit_id"],
                claim_id=row["claim_id"],
                action=row["action"],
                reviewer_note=row["reviewer_note"],
                supplemental_evidence_url=row["supplemental_evidence_url"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def list_ethics_events(
        self,
        *,
        limit: int = 50,
        session_id: str | None = None,
        requester_owner_hash: str | None = None,
    ) -> list[dict]:
        """Return anonymized ethics events WITHOUT exposing raw audit_id or session_id."""
        bounded_limit = min(200, max(1, limit))
        with self._lock, self._connect() as conn:
            if session_id:
                owner_row = conn.execute(
                    "SELECT owner_hash FROM session_owners WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
                recorded_owner = owner_row["owner_hash"] if owner_row is not None else ""
                if not recorded_owner:
                    run_row = conn.execute(
                        "SELECT owner_hash FROM audit_runs WHERE session_id = ? LIMIT 1",
                        (session_id,),
                    ).fetchone()
                    recorded_owner = run_row["owner_hash"] if run_row is not None else ""
                if (
                    requester_owner_hash is not None
                    and recorded_owner
                    and recorded_owner != requester_owner_hash
                ):
                    raise AuditOwnershipError("无权筛选查看其他客户端会话的伦理日志。")

                rows = conn.execute(
                    """
                    SELECT event_id, event_type, summary, created_at
                    FROM ethics_events
                    WHERE session_id = ?
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                    """,
                    (session_id, bounded_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT event_id, event_type, summary, created_at
                    FROM ethics_events
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                    """,
                    (bounded_limit,),
                ).fetchall()

        return [
            {
                "event_id": row["event_id"],
                "event_type": row["event_type"],
                "summary": row["summary"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]
