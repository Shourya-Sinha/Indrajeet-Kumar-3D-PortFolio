"""Long-term memory. Local, separated by kind, searched on demand, fully under the owner's control."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

import numpy as np

from ..core.db import dumps, new_id

if TYPE_CHECKING:
    from ..runtime import Jarvis

# Task history and tool history are kept separately too: they are the `runs` and `tool_calls` tables.
KINDS = {
    "preference": "Preferences",
    "instruction": "Personal instructions",
    "fact": "Facts about you",
    "architecture": "Project architecture",
    "knowledge": "Project knowledge",
    "summary": "Conversation summaries",
    "working": "Working memory",
}

_STOP = set(
    "a an the is are was were be been do does did have has had i me my mine you your we our it its this that these those of to in on at for from with and or but "
    "what which who whom how when where why can could should would will please tell show give about there here not no yes so if then than as by "
    "mera meri mere mujhe main hai hain ho tha thi ka ki ke ko se par pe mein kya kaun kaise kab kahan aur ya bhi toh to batao karo kar do na nahi "
    "मेरा मेरी मेरे मुझे मैं है हैं था थी का की के को से पर में क्या कौन कैसे कब कहाँ और या भी तो बताओ करो".split()
)
_SENSITIVE = [
    re.compile(p, re.I)
    for p in (
        r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b", r"\b[A-Z]{5}\d{4}[A-Z]\b", r"\b(?:\d[ -]?){13,19}\b", r"\b[A-Z]{4}0[A-Z0-9]{6}\b",
        r"\b(?:password|passcode|pin code|otp|cvv|aadhaar|aadhar|pan card|passport|bank account|account number|salary|medical|diagnos\w+|disease)\b",
        r"पासवर्ड|आधार|वेतन|बीमारी",
    )
]  # fmt: skip


class MemoryError_(ValueError):
    """A memory request that cannot be carried out, with a message for the owner."""


def words(text: str) -> list[str]:
    found = re.findall(r"[\w\u0900-\u097f]+", text.lower())
    return [w for w in found if w not in _STOP and len(w) > 1]


def fts_query(text: str, limit: int = 12) -> str:
    """Quoted prefix terms joined with OR, so nothing in the text acts as query syntax."""
    unique = list(dict.fromkeys(words(text)))[:limit]
    return " OR ".join(f'"{w}"*' for w in unique)


def looks_sensitive(text: str) -> bool:
    return any(p.search(text) for p in _SENSITIVE)


class MemoryStore:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self._db = app.db

    # -- editing ------------------------------------------------------------------------------
    def add(
        self, kind: str, content: str, *, title: str = "", scope: str = "", tags: Iterable[str] = (), source: str = "owner",
        pinned: bool = False, sensitive: bool | None = None, ttl_hours: float | None = None,
    ) -> dict[str, Any]:  # fmt: skip
        if kind not in KINDS:
            raise MemoryError_(f"unknown memory kind '{kind}'")
        content = content.strip()
        if not content:
            raise MemoryError_("there is nothing to remember")
        if len(content) > 20_000:
            raise MemoryError_("this is too long for one memory; index the document instead")
        if self._app.secrets.contains_secret(content):
            raise MemoryError_("this looks like a password or key. Credentials belong in the credential store, not in memory")
        same = self._db.one("SELECT id FROM memories WHERE kind=? AND scope=? AND lower(content)=lower(?)", (kind, scope, content))
        if same:
            return self.update(same["id"], pinned=pinned or None)
        now = time.time()
        if ttl_hours is None and kind == "working":
            ttl_hours = self._app.settings.current.memory.working_ttl_hours
        row = {
            "id": new_id("mem"), "kind": kind, "scope": scope, "title": title.strip()[:200], "content": content, "tags": dumps(sorted({t.strip().lower() for t in tags if t.strip()})),
            "source": source, "pinned": int(pinned), "sensitive": int(looks_sensitive(content) if sensitive is None else sensitive), "created_at": now, "updated_at": now,
            "expires_at": now + ttl_hours * 3600 if ttl_hours else None,
        }  # fmt: skip
        with self._db.tx() as conn:
            conn.execute(f"INSERT INTO memories({', '.join(row)}) VALUES({', '.join('?' for _ in row)})", tuple(row.values()))
            conn.execute("INSERT INTO memories_fts(id,title,content,tags) VALUES(?,?,?,?)", (row["id"], row["title"], content, row["tags"]))
        self._changed("saved", row["id"])
        return self.get(row["id"])

    def update(self, memory_id: str, **fields: Any) -> dict[str, Any]:
        current = self._db.one("SELECT * FROM memories WHERE id=?", (memory_id,))
        if current is None:
            raise KeyError("this memory no longer exists")
        allowed = {"kind", "title", "content", "tags", "pinned", "sensitive", "scope", "expires_at"}
        changes = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if "kind" in changes and changes["kind"] not in KINDS:
            raise MemoryError_(f"unknown memory kind '{changes['kind']}'")
        if "content" in changes:
            if not changes["content"].strip():
                raise MemoryError_("the text is empty")
            if self._app.secrets.contains_secret(changes["content"]):
                raise MemoryError_("this looks like a password or key, which memory does not keep")
            changes["embedding"] = None
        if "tags" in changes:
            changes["tags"] = dumps(sorted(changes["tags"]))
        for flag in ("pinned", "sensitive"):
            if flag in changes:
                changes[flag] = int(changes[flag])
        changes["updated_at"] = time.time()
        merged = {**current, **changes}
        with self._db.tx() as conn:
            conn.execute(f"UPDATE memories SET {', '.join(f'{k}=?' for k in changes)} WHERE id=?", (*changes.values(), memory_id))
            conn.execute("DELETE FROM memories_fts WHERE id=?", (memory_id,))
            conn.execute("INSERT INTO memories_fts(id,title,content,tags) VALUES(?,?,?,?)", (memory_id, merged["title"], merged["content"], merged["tags"]))
        self._changed("updated", memory_id)
        return self.get(memory_id)

    def delete(self, memory_id: str) -> None:
        with self._db.tx() as conn:
            if not conn.execute("DELETE FROM memories WHERE id=?", (memory_id,)).rowcount:
                raise KeyError("this memory no longer exists")
            conn.execute("DELETE FROM memories_fts WHERE id=?", (memory_id,))
        self._changed("deleted", memory_id)

    def clear(self, kind: str) -> int:
        with self._db.tx() as conn:
            conn.execute("DELETE FROM memories_fts WHERE id IN (SELECT id FROM memories WHERE kind=?)", (kind,))
            count = conn.execute("DELETE FROM memories WHERE kind=?", (kind,)).rowcount
        self._changed("cleared", kind)
        return count

    def _changed(self, action: str, target: str) -> None:
        self._app.audit.log("system", f"memory {action}", target=target)
        self._app.bus.publish("memory.changed", action=action, id=target)
        if action in ("saved", "updated") and self._app.settings.current.memory.embeddings and self._app.loop and self._app.loop.is_running():
            self._app.loop.call_soon_threadsafe(lambda: self._app.spawn(self.embed_missing(), "memory embeddings"))

    # -- reading ------------------------------------------------------------------------------
    @staticmethod
    def _present(row: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in row.items() if k not in ("embedding", "rank")}
        out["tags"] = json.loads(row["tags"])
        out["pinned"], out["sensitive"] = bool(row["pinned"]), bool(row["sensitive"])
        out["embedded"] = row.get("embedding") is not None
        return out

    def get(self, memory_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM memories WHERE id=?", (memory_id,))
        if row is None:
            raise KeyError("this memory no longer exists")
        return self._present(row)

    def list(self, kind: str = "", scope: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        where, params = ["(expires_at IS NULL OR expires_at>?)"], [time.time()]
        if kind:
            where.append("kind=?")
            params.append(kind)
        if scope is not None:
            where.append("scope=?")
            params.append(scope)
        rows = self._db.query(f"SELECT * FROM memories WHERE {' AND '.join(where)} ORDER BY pinned DESC, updated_at DESC LIMIT ?", [*params, limit])
        return [self._present(r) for r in rows]

    def counts(self) -> dict[str, int]:
        found = {r["kind"]: r["n"] for r in self._db.query("SELECT kind, COUNT(*) n FROM memories GROUP BY kind")}
        return {k: found.get(k, 0) for k in KINDS}

    async def search(self, query: str, *, kinds: Iterable[str] = (), scope: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        """Word search and meaning search, merged by rank. Works without an embedding model too."""
        kinds = list(kinds)
        now = time.time()
        filters, params = ["(m.expires_at IS NULL OR m.expires_at>?)"], [now]
        if kinds:
            filters.append(f"m.kind IN ({','.join('?' for _ in kinds)})")
            params += kinds
        if scope is not None:
            filters.append("(m.scope='' OR m.scope=?)")
            params.append(scope)
        clause = " AND ".join(filters)
        ranked: list[list[str]] = []
        rows: dict[str, dict[str, Any]] = {}
        if match := fts_query(query):
            hits = self._db.query(f"SELECT m.* FROM memories_fts f JOIN memories m ON m.id=f.id WHERE memories_fts MATCH ? AND {clause} ORDER BY bm25(memories_fts) LIMIT 40", [match, *params])
            ranked.append([h["id"] for h in hits])
            rows.update({h["id"]: h for h in hits})
        if self._app.settings.current.memory.embeddings and self._db.scalar("SELECT 1 FROM memories WHERE embedding IS NOT NULL LIMIT 1"):
            found = await self._app.router.embed([query])
            if found:
                vectors, model = found
                candidates = self._db.query(f"SELECT m.* FROM memories m WHERE m.embedding IS NOT NULL AND m.embedding_model=? AND {clause}", [model, *params])
                if candidates:
                    matrix = np.stack([np.frombuffer(c["embedding"], dtype=np.float32) for c in candidates])
                    target = np.asarray(vectors[0], dtype=np.float32)
                    scores = matrix @ (target / (np.linalg.norm(target) or 1))
                    order = [i for i in np.argsort(-scores)[:40] if scores[i] > 0.45]
                    ranked.append([candidates[i]["id"] for i in order])
                    rows.update({candidates[i]["id"]: candidates[i] for i in order})
        fused: dict[str, float] = {}
        for ids in ranked:
            for position, item in enumerate(ids):
                fused[item] = fused.get(item, 0) + 1 / (30 + position)
        best = sorted(fused, key=lambda i: fused[i] + (0.005 if rows[i]["pinned"] else 0), reverse=True)[:limit]
        return [self._present(rows[i]) for i in best]

    async def context_for(self, query: str, project_id: str | None) -> list[dict[str, Any]]:
        """What one request needs to know: standing instructions first, then what is relevant."""
        config = self._app.settings.current.memory
        if not config.enabled or not config.max_context_items:
            return []
        scope = project_id or ""
        pinned = [m for m in self.list("instruction") + self.list("preference") if m["pinned"] or m["kind"] == "instruction"]
        relevant = await self.search(query, kinds=["preference", "fact", "architecture", "knowledge", "working"], scope=scope, limit=config.max_context_items)
        chosen, used = [], 0
        for memory in {m["id"]: m for m in [*pinned, *relevant]}.values():
            size = len(memory["content"])
            if len(chosen) >= config.max_context_items or used + size > config.max_context_chars:
                continue
            chosen.append(memory)
            used += size
        if chosen:
            marks = ",".join("?" for _ in chosen)
            self._db.execute(f"UPDATE memories SET use_count=use_count+1, last_used_at=? WHERE id IN ({marks})", [time.time(), *[m["id"] for m in chosen]])
        return chosen

    # -- upkeep -------------------------------------------------------------------------------
    async def embed_missing(self) -> int:
        rows = self._db.query("SELECT id, title, content FROM memories WHERE embedding IS NULL LIMIT 64")
        if not rows:
            return 0
        found = await self._app.router.embed([f"{r['title']}\n{r['content']}"[:4000] for r in rows])
        if not found:
            return 0
        vectors, model = found
        for row, vector in zip(rows, vectors, strict=True):
            array = np.asarray(vector, dtype=np.float32)
            array /= np.linalg.norm(array) or 1
            self._db.update("memories", row["id"], embedding=array.tobytes(), embedding_model=model)
        return len(rows)

    async def rebuild_embeddings(self) -> int:
        self._db.execute("UPDATE memories SET embedding=NULL, embedding_model=NULL")
        total = 0
        while done := await self.embed_missing():
            total += done
            await asyncio.sleep(0)
        return total

    def apply_retention(self) -> None:
        settings = self._app.settings.current.retention
        now = time.time()
        with self._db.tx() as conn:
            conn.execute("DELETE FROM memories_fts WHERE id IN (SELECT id FROM memories WHERE expires_at IS NOT NULL AND expires_at<?)", (now,))
            conn.execute("DELETE FROM memories WHERE expires_at IS NOT NULL AND expires_at<?", (now,))
            if settings.conversations_days:
                cutoff = now - settings.conversations_days * 86400
                conn.execute("DELETE FROM conversations WHERE updated_at<?", (cutoff,))
                conn.execute("DELETE FROM runs WHERE created_at<?", (cutoff,))
                conn.execute("DELETE FROM tool_calls WHERE started_at<?", (cutoff,))
            if settings.audit_days:
                conn.execute("DELETE FROM approvals WHERE requested_at<?", (now - settings.audit_days * 86400,))
        self._app.audit.prune(settings.audit_days)
        self._app.metrics.prune(settings.metrics_days)

    # -- export -------------------------------------------------------------------------------
    def export(self) -> dict[str, Any]:
        rows = self._db.query("SELECT * FROM memories ORDER BY created_at")
        keep = ("kind", "scope", "title", "content", "tags", "source", "pinned", "sensitive", "created_at", "updated_at", "expires_at")
        return {"format": "jarvis-memory", "version": 1, "exported_at": time.time(), "memories": [{k: self._present(r)[k] for k in keep} for r in rows]}

    def import_(self, data: dict[str, Any]) -> int:
        if data.get("format") != "jarvis-memory":
            raise MemoryError_("this is not a JARVIS memory export")
        count = 0
        for item in data.get("memories", []):
            self.add(
                item["kind"], item["content"], title=item.get("title", ""), scope=item.get("scope", ""), tags=item.get("tags", []), source=item.get("source", "import"),
                pinned=bool(item.get("pinned")), sensitive=bool(item.get("sensitive")),
            )  # fmt: skip
            count += 1
        return count
