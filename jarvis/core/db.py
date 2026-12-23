"""SQLite storage with ordered migrations. Local, single file, survives restarts."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

# Devanagari vowel signs are combining marks (Mn, Mc). Without them in the token classes,
# SQLite would split Hindi words in the middle.
_FTS = "tokenize=\"unicode61 categories 'L* N* Co Mn Mc'\""

MIGRATIONS: list[str] = [
    f"""
    CREATE TABLE kv(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE sessions(token_hash TEXT PRIMARY KEY, label TEXT, created_at REAL, last_seen REAL, expires_at REAL);

    CREATE TABLE conversations(
        id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', created_at REAL, updated_at REAL,
        summary TEXT NOT NULL DEFAULT '', summarized_through REAL NOT NULL DEFAULT 0, project_id TEXT);
    CREATE TABLE messages(
        id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        run_id TEXT, role TEXT NOT NULL, content TEXT NOT NULL, meta TEXT NOT NULL DEFAULT '{{}}', created_at REAL);
    CREATE INDEX messages_conv ON messages(conversation_id, created_at);
    CREATE TABLE runs(
        id TEXT PRIMARY KEY, conversation_id TEXT, source TEXT, text TEXT, agent TEXT, status TEXT, error TEXT,
        provider TEXT, model TEXT, route TEXT, steps INTEGER DEFAULT 0, tokens_in INTEGER DEFAULT 0,
        tokens_out INTEGER DEFAULT 0, project_id TEXT, created_at REAL, started_at REAL, finished_at REAL);
    CREATE INDEX runs_created ON runs(created_at);
    CREATE TABLE tool_calls(
        id TEXT PRIMARY KEY, run_id TEXT, tool TEXT, actor TEXT, level INTEGER, status TEXT, summary TEXT,
        target TEXT, args TEXT, result TEXT, error TEXT, approval_id TEXT, started_at REAL, duration_ms REAL);
    CREATE INDEX tool_calls_run ON tool_calls(run_id);
    CREATE INDEX tool_calls_started ON tool_calls(started_at);
    CREATE TABLE approvals(
        id TEXT PRIMARY KEY, run_id TEXT, call_id TEXT, tool TEXT, level INTEGER, summary TEXT, target TEXT,
        reason TEXT, detail TEXT, digest TEXT, status TEXT, scope TEXT, requested_at REAL, decided_at REAL);

    CREATE TABLE audit(
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, actor TEXT, kind TEXT, action TEXT, target TEXT,
        status TEXT, level INTEGER, run_id TEXT, duration_ms REAL, detail TEXT, prev_hash TEXT, hash TEXT);
    CREATE INDEX audit_ts ON audit(ts);
    CREATE INDEX audit_kind ON audit(kind, ts);
    CREATE TABLE metrics(id INTEGER PRIMARY KEY, ts REAL, name TEXT, value REAL, labels TEXT);
    CREATE INDEX metrics_name ON metrics(name, ts);

    CREATE TABLE usage_ledger(
        day TEXT, provider TEXT, model TEXT, requests INTEGER DEFAULT 0, tokens_in INTEGER DEFAULT 0,
        tokens_out INTEGER DEFAULT 0, errors INTEGER DEFAULT 0, PRIMARY KEY(day, provider, model));
    CREATE TABLE model_state(key TEXT PRIMARY KEY, data TEXT, updated_at REAL);

    CREATE TABLE memories(
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, scope TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '',
        content TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '[]', source TEXT NOT NULL DEFAULT 'owner',
        pinned INTEGER NOT NULL DEFAULT 0, sensitive INTEGER NOT NULL DEFAULT 0, created_at REAL, updated_at REAL,
        last_used_at REAL,
        use_count INTEGER NOT NULL DEFAULT 0, expires_at REAL, embedding BLOB, embedding_model TEXT);
    CREATE INDEX memories_kind ON memories(kind, scope);
    CREATE VIRTUAL TABLE memories_fts USING fts5(id UNINDEXED, title, content, tags, {_FTS});

    CREATE TABLE doc_folders(id TEXT PRIMARY KEY, path TEXT UNIQUE, label TEXT, added_at REAL, indexed_at REAL, files INTEGER DEFAULT 0);
    CREATE TABLE documents(
        id TEXT PRIMARY KEY, folder_id TEXT REFERENCES doc_folders(id) ON DELETE CASCADE, path TEXT UNIQUE,
        title TEXT, size INTEGER, mtime REAL, indexed_at REAL, chunks INTEGER);
    CREATE VIRTUAL TABLE doc_chunks USING fts5(document_id UNINDEXED, ord UNINDEXED, title, body, {_FTS});

    CREATE TABLE projects(
        id TEXT PRIMARY KEY, name TEXT, path TEXT UNIQUE, profile TEXT NOT NULL DEFAULT '{{}}', created_at REAL,
        opened_at REAL, indexed_at REAL);
    CREATE TABLE code_files(
        id INTEGER PRIMARY KEY, project_id TEXT REFERENCES projects(id) ON DELETE CASCADE, path TEXT, language TEXT,
        size INTEGER, mtime REAL, lines INTEGER, UNIQUE(project_id, path));
    CREATE TABLE symbols(project_id TEXT, file_id INTEGER REFERENCES code_files(id) ON DELETE CASCADE, name TEXT, kind TEXT, line INTEGER);
    CREATE INDEX symbols_name ON symbols(project_id, name);
    CREATE INDEX symbols_file ON symbols(file_id);
    CREATE VIRTUAL TABLE code_chunks USING fts5(project_id UNINDEXED, file_id UNINDEXED, path, start_line UNINDEXED, body,
        tokenize="unicode61 tokenchars '_'");
    CREATE TABLE changesets(
        id TEXT PRIMARY KEY, project_id TEXT, run_id TEXT, title TEXT, explanation TEXT, status TEXT, files TEXT,
        finding_id TEXT, created_at REAL, applied_at REAL, test_run_id TEXT);
    CREATE TABLE test_runs(
        id TEXT PRIMARY KEY, project_id TEXT, run_id TEXT, command TEXT, status TEXT, passed INTEGER, failed INTEGER,
        skipped INTEGER, exit_code INTEGER, output TEXT, started_at REAL, duration_ms REAL);

    CREATE TABLE scopes(
        id TEXT PRIMARY KEY, name TEXT, targets TEXT, statement TEXT, granted_at REAL, expires_at REAL, revoked_at REAL);
    CREATE TABLE scans(
        id TEXT PRIMARY KEY, kind TEXT, target TEXT, project_id TEXT, status TEXT, engines TEXT, summary TEXT,
        error TEXT, started_at REAL, finished_at REAL);
    CREATE TABLE findings(
        id TEXT PRIMARY KEY, scan_id TEXT, project_id TEXT, fingerprint TEXT, engine TEXT, rule TEXT, severity TEXT,
        confidence TEXT, category TEXT, title TEXT, file TEXT, line INTEGER, evidence TEXT, remediation TEXT, reference TEXT,
        status TEXT, first_seen REAL, last_seen REAL, note TEXT NOT NULL DEFAULT '');
    CREATE UNIQUE INDEX findings_fp ON findings(fingerprint);

    CREATE TABLE research_notes(id TEXT PRIMARY KEY, question TEXT, title TEXT, content TEXT, sources TEXT, created_at REAL);
    CREATE TABLE workflows(
        id TEXT PRIMARY KEY, name TEXT, description TEXT, steps TEXT, trigger TEXT, enabled INTEGER, preapproved TEXT,
        created_at REAL, updated_at REAL, last_run_at REAL, next_run_at REAL);
    CREATE TABLE workflow_runs(
        id TEXT PRIMARY KEY, workflow_id TEXT, trigger TEXT, status TEXT, log TEXT, started_at REAL, finished_at REAL);
    """,
]


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def dumps_within(value: Any, limit: int) -> str:
    """JSON of at most `limit` characters. The longest texts in it are cut, so that it can still be read back."""
    text = dumps(value)
    for longest in (limit // 2, limit // 8, 300, 40):
        if len(text) <= limit:
            return text
        text = dumps(in_every_text(lambda t, n=longest: t if len(t) <= n else f"{t[:n]}…", value))
    return text if len(text) <= limit else dumps({"shortened": text[: limit // 3]})


def in_every_text(change: Callable[[str], str], value: Any) -> Any:
    """Applies `change` to every text inside nested data, so that the data stays valid JSON."""
    if isinstance(value, dict):
        return {k: in_every_text(change, v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [in_every_text(change, v) for v in value]
    return value if value is None or isinstance(value, bool | int | float) else change(str(value))


class Database:
    """One WAL connection behind a lock. Statements are short, so callers on the event loop are fine."""

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=10)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._migrate()

    def _migrate(self) -> None:
        version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError(
                f"this database was written by a newer JARVIS (schema {version}, this build knows {len(MIGRATIONS)})"
            )
        for index in range(version, len(MIGRATIONS)):
            self._conn.executescript(f"BEGIN;{MIGRATIONS[index]};PRAGMA user_version={index + 1};COMMIT;")

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).rowcount

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
            return dict(row) if row else None

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
            return row[0] if row else None

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def insert(self, table: str, row: dict[str, Any]) -> None:
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.execute(f"INSERT INTO {table}({cols}) VALUES({marks})", row.values())

    def update(self, table: str, row_id: str, **fields: Any) -> int:
        sets = ", ".join(f"{k}=?" for k in fields)
        return self.execute(f"UPDATE {table} SET {sets} WHERE id=?", [*fields.values(), row_id])

    # Small key/value area for state that does not deserve its own table.
    def kv_get(self, key: str, default: Any = None) -> Any:
        raw = self.scalar("SELECT value FROM kv WHERE key=?", (key,))
        return default if raw is None else json.loads(raw)

    def kv_set(self, key: str, value: Any) -> None:
        self.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, dumps(value)))

    def nothing_runs(self) -> None:
        """Ends what the records still call running. True only when JARVIS starts, and after a backup was restored."""
        cut_off, now = "JARVIS was closed while this ran", time.time()
        with self.tx() as conn:
            conn.execute("UPDATE runs SET status='interrupted', error=?, finished_at=? WHERE status IN ('running','queued')", (cut_off, now))
            conn.execute("UPDATE tool_calls SET status='cancelled', error=? WHERE status IN ('running','waiting')", (cut_off,))
            conn.execute("UPDATE approvals SET status='expired', decided_at=? WHERE status='pending'", (now,))
            conn.execute("UPDATE workflow_runs SET status='interrupted', finished_at=? WHERE status='running'", (now,))
            conn.execute("UPDATE scans SET status='cancelled', finished_at=? WHERE status='running'", (now,))

    def backup_to(self, path: Path) -> None:
        dest = sqlite3.connect(str(path))
        try:
            with self._lock:
                self._conn.backup(dest)
        finally:
            dest.close()

    def restore_from(self, path: Path) -> None:
        source = sqlite3.connect(str(path))
        try:
            if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("the backup database is damaged")
            if source.execute("PRAGMA user_version").fetchone()[0] > len(MIGRATIONS):
                raise ValueError("the backup comes from a newer version of JARVIS")
            with self._lock:
                source.backup(self._conn)
                self._migrate()
        finally:
            source.close()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def now() -> float:
    return time.time()
