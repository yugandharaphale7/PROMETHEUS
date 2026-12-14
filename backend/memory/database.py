"""SQLite persistence for PROMETHEUS.

One file holds conversation history, system events, user preferences, approval
records and execution history. Connections are short-lived so the database can
be used from FastAPI's threadpool without sharing a connection across threads.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    subsystem TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    payload TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_created ON events (created_at DESC);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_conversations_thread ON conversations (conversation_id, id);

CREATE TABLE IF NOT EXISTS preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    params TEXT NOT NULL,
    params_hash TEXT NOT NULL,
    summary TEXT NOT NULL,
    scope TEXT NOT NULL,
    consequences TEXT NOT NULL,
    risk TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decided_at TEXT,
    used_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals (status, created_at DESC);

CREATE TABLE IF NOT EXISTS executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    approval_id TEXT NOT NULL,
    tool TEXT NOT NULL,
    params TEXT NOT NULL,
    status TEXT NOT NULL,
    output TEXT,
    error TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_executions_created ON executions (id DESC);
"""

# Full-text search is optional: some SQLite builds omit FTS5. If it is missing
# the memory subsystem falls back to LIKE queries instead of failing to start.
FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS conversations_fts
    USING fts5(content, content='conversations', content_rowid='id');

CREATE TRIGGER IF NOT EXISTS conversations_ai AFTER INSERT ON conversations BEGIN
    INSERT INTO conversations_fts (rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER IF NOT EXISTS conversations_ad AFTER DELETE ON conversations BEGIN
    INSERT INTO conversations_fts (conversations_fts, rowid, content)
        VALUES ('delete', old.id, old.content);
END;
CREATE TRIGGER IF NOT EXISTS conversations_au AFTER UPDATE ON conversations BEGIN
    INSERT INTO conversations_fts (conversations_fts, rowid, content)
        VALUES ('delete', old.id, old.content);
    INSERT INTO conversations_fts (rowid, content) VALUES (new.id, new.content);
END;
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Database:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fts_enabled = False
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            try:
                conn.executescript(FTS_SCHEMA)
                self.fts_enabled = True
            except sqlite3.OperationalError:
                self.fts_enabled = False

    # -- events -----------------------------------------------------------
    def add_event(
        self,
        kind: str,
        subsystem: str,
        message: str,
        level: str = "info",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        created_at = utc_now()
        with self.connect() as conn:
            cursor = conn.execute(
                "INSERT INTO events (kind, subsystem, level, message, payload, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    kind,
                    subsystem,
                    level,
                    message,
                    json.dumps(payload) if payload else None,
                    created_at,
                ),
            )
            event_id = cursor.lastrowid
        return {
            "id": event_id,
            "kind": kind,
            "subsystem": subsystem,
            "level": level,
            "message": message,
            "payload": payload or {},
            "created_at": created_at,
        }

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        events = []
        for row in reversed(rows):
            item = dict(row)
            item["payload"] = json.loads(item["payload"]) if item["payload"] else {}
            events.append(item)
        return events

    # -- conversations ----------------------------------------------------
    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        created_at = utc_now()
        with self.connect() as conn:
            cursor = conn.execute(
                "INSERT INTO conversations (conversation_id, role, content, meta, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    conversation_id,
                    role,
                    content,
                    json.dumps(meta) if meta else None,
                    created_at,
                ),
            )
            message_id = cursor.lastrowid
        return {
            "id": message_id,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "meta": meta or {},
            "created_at": created_at,
        }

    def recent_messages(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM conversations ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        messages = []
        for row in reversed(rows):
            item = dict(row)
            item["meta"] = json.loads(item["meta"]) if item["meta"] else {}
            messages.append(item)
        return messages

    def conversation_messages(
        self, conversation_id: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM conversations WHERE conversation_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
        messages = []
        for row in reversed(rows):
            item = dict(row)
            item["meta"] = json.loads(item["meta"]) if item["meta"] else {}
            messages.append(item)
        return messages

    def search_messages(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        query = query.strip()
        if not query:
            return []
        with self.connect() as conn:
            if self.fts_enabled:
                try:
                    rows = conn.execute(
                        "SELECT c.* FROM conversations_fts f"
                        " JOIN conversations c ON c.id = f.rowid"
                        " WHERE conversations_fts MATCH ? ORDER BY c.id DESC LIMIT ?",
                        (_fts_query(query), limit),
                    ).fetchall()
                except sqlite3.OperationalError:
                    rows = self._like_search(conn, query, limit)
            else:
                rows = self._like_search(conn, query, limit)
        results = []
        for row in rows:
            item = dict(row)
            item["meta"] = json.loads(item["meta"]) if item["meta"] else {}
            results.append(item)
        return results

    @staticmethod
    def _like_search(
        conn: sqlite3.Connection, query: str, limit: int
    ) -> list[sqlite3.Row]:
        return conn.execute(
            "SELECT * FROM conversations WHERE content LIKE ? ORDER BY id DESC LIMIT ?",
            (f"%{query}%", limit),
        ).fetchall()

    # -- preferences ------------------------------------------------------
    def set_preference(self, key: str, value: Any) -> dict[str, Any]:
        updated_at = utc_now()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO preferences (key, value, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value,"
                " updated_at = excluded.updated_at",
                (key, json.dumps(value), updated_at),
            )
        return {"key": key, "value": value, "updated_at": updated_at}

    def get_preferences(self) -> dict[str, Any]:
        with self.connect() as conn:
            rows = conn.execute("SELECT key, value FROM preferences").fetchall()
        return {row["key"]: json.loads(row["value"]) for row in rows}

    # -- approvals --------------------------------------------------------
    def create_approval(self, approval: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO approvals (id, tool, params, params_hash, summary, scope,"
                " consequences, risk, status, created_at, expires_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
                (
                    approval["id"],
                    approval["tool"],
                    approval["params"],
                    approval["params_hash"],
                    approval["summary"],
                    approval["scope"],
                    approval["consequences"],
                    approval["risk"],
                    approval["created_at"],
                    approval["expires_at"],
                ),
            )

    def get_approval(self, approval_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
        return _row_to_dict(row)

    def list_pending_approvals(self) -> list[dict[str, Any]]:
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                "UPDATE approvals SET status = 'expired', decided_at = ?"
                " WHERE status = 'pending' AND expires_at <= ?",
                (now, now),
            )
            rows = conn.execute(
                "SELECT * FROM approvals WHERE status = 'pending' ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def claim_approval(self, approval_id: str) -> tuple[dict[str, Any] | None, str]:
        """Atomically move a pending approval to `used`.

        Returns (row, reason) where reason is one of: ok, missing, expired,
        reused, denied, failed, pending.
        """
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
            if row is None:
                return None, "missing"
            approval = dict(row)
            status = approval["status"]
            if status != "pending":
                return approval, "reused" if status == "used" else status
            if approval["expires_at"] <= utc_now():
                conn.execute(
                    "UPDATE approvals SET status = 'expired', decided_at = ? WHERE id = ?",
                    (utc_now(), approval_id),
                )
                return approval, "expired"
            conn.execute(
                "UPDATE approvals SET status = 'used', used_at = ? WHERE id = ?",
                (utc_now(), approval_id),
            )
            return approval, "ok"

    def decide_approval(self, approval_id: str, decision: str) -> tuple[dict[str, Any] | None, str]:
        """Record a denial. Only pending approvals can be decided."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
            if row is None:
                return None, "missing"
            approval = dict(row)
            if approval["status"] != "pending":
                return approval, approval["status"]
            if approval["expires_at"] <= utc_now():
                conn.execute(
                    "UPDATE approvals SET status = 'expired', decided_at = ? WHERE id = ?",
                    (utc_now(), approval_id),
                )
                return approval, "expired"
            conn.execute(
                "UPDATE approvals SET status = ?, decided_at = ? WHERE id = ?",
                (decision, utc_now(), approval_id),
            )
            return approval, "ok"

    # -- executions -------------------------------------------------------
    def add_execution(self, execution: dict[str, Any]) -> dict[str, Any]:
        with self.connect() as conn:
            cursor = conn.execute(
                "INSERT INTO executions (approval_id, tool, params, status, output, error,"
                " started_at, finished_at, duration_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    execution["approval_id"],
                    execution["tool"],
                    execution["params"],
                    execution["status"],
                    execution["output"],
                    execution["error"],
                    execution["started_at"],
                    execution["finished_at"],
                    execution["duration_ms"],
                ),
            )
            execution_id = cursor.lastrowid
        return {**execution, "id": execution_id}

    def recent_executions(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM executions ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    # -- statistics -------------------------------------------------------
    def stats(self) -> dict[str, Any]:
        with self.connect() as conn:
            counts = {
                "events": conn.execute("SELECT COUNT(*) FROM events").fetchone()[0],
                "messages": conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0],
                "approvals": conn.execute("SELECT COUNT(*) FROM approvals").fetchone()[0],
                "executions": conn.execute("SELECT COUNT(*) FROM executions").fetchone()[0],
            }
        try:
            counts["database_bytes"] = self.path.stat().st_size
        except OSError:
            counts["database_bytes"] = 0
        counts["fts_enabled"] = self.fts_enabled
        return counts


def _fts_query(query: str) -> str:
    """Turn free text into a safe FTS5 prefix query (quoted tokens)."""
    tokens = [token for token in query.replace('"', " ").split() if token]
    if not tokens:
        return '""'
    return " ".join(f'"{token}"*' for token in tokens)
