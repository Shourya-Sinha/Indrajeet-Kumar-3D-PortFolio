"""Append-only activity log. Each row carries a hash of the previous one, so edits show up."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from typing import Any

from .db import Database, dumps, dumps_within, in_every_text
from .events import EventBus

KINDS = ("command", "model", "tool", "permission", "security", "settings", "voice", "system", "error", "automation")


class AuditLog:
    def __init__(self, db: Database, bus: EventBus, redact: Callable[[str], str]) -> None:
        self._db = db
        self._bus = bus
        self._redact = redact

    @staticmethod
    def _hash(prev: str, body: str) -> str:
        return hashlib.sha256(f"{prev}\n{body}".encode()).hexdigest()

    @staticmethod
    def _body(row: dict[str, Any]) -> str:
        keys = ("ts", "actor", "kind", "action", "target", "status", "level", "run_id", "duration_ms", "detail")
        return dumps([row[k] for k in keys])

    def log(
        self,
        kind: str,
        action: str,
        *,
        actor: str = "system",
        target: str = "",
        status: str = "ok",
        level: int | None = None,
        run_id: str | None = None,
        duration_ms: float | None = None,
        **detail: Any,
    ) -> int:
        row: dict[str, Any] = {
            "ts": round(time.time(), 3),
            "actor": actor,
            "kind": kind,
            "action": self._redact(action)[:500],
            "target": self._redact(str(target))[:500],
            "status": status,
            "level": level,
            "run_id": run_id,
            "duration_ms": None if duration_ms is None else round(duration_ms, 1),
            "detail": dumps_within(in_every_text(self._redact, detail), 8000),
        }
        with self._db.tx() as conn:
            last = conn.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
            row["prev_hash"] = last[0] if last else self._db_anchor(conn)
            row["hash"] = self._hash(row["prev_hash"], self._body(row))
            cur = conn.execute(
                f"INSERT INTO audit({', '.join(row)}) VALUES({', '.join('?' for _ in row)})", tuple(row.values())
            )
            row["id"] = cur.lastrowid
        self._bus.publish("audit", **self.present(row))
        return int(row["id"])

    @staticmethod
    def _db_anchor(conn: Any) -> str:
        """After old rows are pruned, the chain continues from the last pruned hash."""
        row = conn.execute("SELECT value FROM kv WHERE key='audit_anchor'").fetchone()
        return json.loads(row[0]) if row else ""

    @staticmethod
    def present(row: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in row.items() if k not in ("prev_hash", "hash")}
        try:
            out["detail"] = json.loads(row["detail"] or "{}")
        except ValueError:
            out["detail"] = {"text": row["detail"]}
        return out

    def search(
        self, *, kind: str = "", status: str = "", text: str = "", run_id: str = "", before: int | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        where, params = ["1=1"], []
        for column, value in (("kind", kind), ("status", status), ("run_id", run_id)):
            if value:
                where.append(f"{column}=?")
                params.append(value)
        if text:
            where.append("(action LIKE ? OR target LIKE ? OR detail LIKE ? OR actor LIKE ?)")
            params += [f"%{text}%"] * 4
        if before:
            where.append("id<?")
            params.append(before)
        rows = self._db.query(f"SELECT * FROM audit WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?", [*params, min(limit, 1000)])
        return [self.present(r) for r in rows]

    def verify(self) -> dict[str, Any]:
        prev = self._db.kv_get("audit_anchor", "")
        count = 0
        for row in self._db.query("SELECT * FROM audit ORDER BY id"):
            if row["prev_hash"] != prev or row["hash"] != self._hash(prev, self._body(row)):
                return {"ok": False, "checked": count, "broken_at": row["id"]}
            prev = row["hash"]
            count += 1
        return {"ok": True, "checked": count, "broken_at": None}

    def prune(self, days: int) -> int:
        if days <= 0:
            return 0
        cutoff = time.time() - days * 86400
        with self._db.tx() as conn:
            last = conn.execute("SELECT id, hash FROM audit WHERE ts<? ORDER BY id DESC LIMIT 1", (cutoff,)).fetchone()
            if not last:
                return 0
            conn.execute(
                "INSERT INTO kv(key,value) VALUES('audit_anchor',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (dumps(last["hash"]),),
            )
            return conn.execute("DELETE FROM audit WHERE id<=?", (last["id"],)).rowcount
