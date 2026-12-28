"""Audit log and change proposals, in SQLite."""

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
    arguments TEXT NOT NULL, outcome TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending','executing','executed','rejected','failed')),
    purchase_order TEXT NOT NULL, item TEXT NOT NULL, schedule_line TEXT NOT NULL,
    current_date_value TEXT NOT NULL, new_date_value TEXT NOT NULL, etag TEXT NOT NULL,
    reason TEXT NOT NULL, decided_by TEXT, decided_at TEXT, result TEXT
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
    BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
    BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END;
"""


def _now() -> datetime:
    return datetime.now(UTC)


class State:
    def __init__(self, path: Path):
        self._path = path
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def audit(self, actor: str, action: str, arguments: dict[str, Any], outcome: str, detail: str = "") -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO audit (at, actor, action, arguments, outcome, detail) VALUES (?,?,?,?,?,?)",
                (_now().isoformat(), actor, action, json.dumps(arguments, default=str), outcome, detail),
            )

    def audit_entries(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))]

    def add_proposal(
        self,
        *,
        order: str,
        item: str,
        line: str,
        current: date,
        new: date,
        etag: str,
        reason: str,
        ttl_hours: int,
    ) -> dict[str, Any]:
        proposal_id = uuid.uuid4().hex[:12]
        with self._db() as db:
            db.execute(
                "INSERT INTO proposals (id, created_at, expires_at, status, purchase_order, item, schedule_line,"
                " current_date_value, new_date_value, etag, reason) VALUES (?,?,?,'pending',?,?,?,?,?,?,?)",
                (
                    proposal_id,
                    _now().isoformat(),
                    (_now() + timedelta(hours=ttl_hours)).isoformat(),
                    order,
                    item,
                    line,
                    current.isoformat(),
                    new.isoformat(),
                    etag,
                    reason,
                ),
            )
        return self.proposal(proposal_id)

    def proposal(self, proposal_id: str) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        if row is None:
            raise KeyError(proposal_id)
        found = dict(row)
        if found["status"] == "pending" and found["expires_at"] <= _now().isoformat():
            found["status"] = "expired"
        return found

    def pending(self) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM proposals WHERE status = 'pending' AND expires_at > ? ORDER BY created_at",
                (_now().isoformat(),),
            )
            return [dict(r) for r in rows]

    def decide(self, proposal_id: str, status: str, actor: str) -> bool:
        """Claim a pending proposal. Atomic, so two approvers cannot both execute it."""
        with self._db() as db:
            cursor = db.execute(
                "UPDATE proposals SET status = ?, decided_by = ?, decided_at = ?"
                " WHERE id = ? AND status = 'pending' AND expires_at > ?",
                (status, actor, _now().isoformat(), proposal_id, _now().isoformat()),
            )
            return cursor.rowcount == 1

    def finish(self, proposal_id: str, status: str, result: str) -> None:
        with self._db() as db:
            db.execute("UPDATE proposals SET status = ?, result = ? WHERE id = ?", (status, result, proposal_id))
