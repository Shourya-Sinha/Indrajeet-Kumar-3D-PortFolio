"""Searchable index of the owner's notes and documents. Text stays in the local database."""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.db import new_id
from ..research.page import read_html
from ..tools.base import ToolError
from ..tools.extract import DOCUMENT_TYPES, TEXT_TYPES, extract_text
from ..tools.files import SKIP_DIRS
from .store import fts_query

if TYPE_CHECKING:
    from ..runtime import Jarvis

CHUNK = 1200


def chunks(text: str) -> list[str]:
    """Split at blank lines into pieces of about CHUNK characters, keeping headings with their text."""
    out, current = [], ""
    for block in re.split(r"\n\s*\n", text):
        block = block.strip()
        while len(block) > CHUNK * 1.5:
            cut = block.rfind(" ", CHUNK // 2, CHUNK) + 1 or CHUNK
            out.append((current + "\n\n" + block[:cut]).strip())
            current, block = "", block[cut:]
        if len(current) + len(block) > CHUNK and current:
            out.append(current)
            current = ""
        current = f"{current}\n\n{block}".strip()
    if current:
        out.append(current)
    return out


class DocumentIndex:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self._busy = asyncio.Lock()

    def folders(self) -> list[dict[str, Any]]:
        return self._app.db.query("SELECT * FROM doc_folders ORDER BY label")

    async def add_folder(self, raw: str) -> dict[str, Any]:
        path = self._app.path_policy.check(raw)
        if not path.is_dir():
            raise ToolError(f"{path} is not a folder.")
        row = self._app.db.one("SELECT id FROM doc_folders WHERE path=?", (str(path),))
        folder_id = row["id"] if row else new_id("fold")
        if not row:
            self._app.db.insert("doc_folders", {"id": folder_id, "path": str(path), "label": path.name, "added_at": time.time()})
        return await self.index(folder_id)

    def remove_folder(self, folder_id: str) -> None:
        with self._app.db.tx() as conn:
            conn.execute("DELETE FROM doc_chunks WHERE document_id IN (SELECT id FROM documents WHERE folder_id=?)", (folder_id,))
            conn.execute("DELETE FROM doc_folders WHERE id=?", (folder_id,))

    async def index(self, folder_id: str) -> dict[str, Any]:
        folder = self._app.db.one("SELECT * FROM doc_folders WHERE id=?", (folder_id,))
        if folder is None:
            raise KeyError("this folder is not indexed")
        async with self._busy:
            result = await asyncio.to_thread(self._index, folder)
        self._app.bus.publish("documents.indexed", folder=folder["label"], **result)
        return {**folder, **result}

    def _index(self, folder: dict[str, Any]) -> dict[str, Any]:
        db, root = self._app.db, self._app.path_policy.check(folder["path"])
        known = {r["path"]: r for r in db.query("SELECT id, path, mtime, size FROM documents WHERE folder_id=?", (folder["id"],))}
        seen, added, skipped = set(), 0, 0
        limit = self._app.settings.current.files.max_read_kb * 1024
        for path in self._files(root):
            stat = path.stat()
            key = str(path)
            seen.add(key)
            old = known.get(key)
            if old and old["mtime"] == stat.st_mtime and old["size"] == stat.st_size:
                continue
            try:
                text = extract_text(path, limit)
                parts = chunks(read_html(text, "").text if path.suffix.lower() in (".html", ".htm") else text)
            except (ToolError, OSError, ValueError):
                skipped += 1
                continue
            doc_id = old["id"] if old else new_id("doc")
            with db.tx() as conn:
                conn.execute("DELETE FROM doc_chunks WHERE document_id=?", (doc_id,))
                conn.execute(
                    "INSERT INTO documents(id,folder_id,path,title,size,mtime,indexed_at,chunks) VALUES(?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(id) DO UPDATE SET size=excluded.size, mtime=excluded.mtime, indexed_at=excluded.indexed_at, chunks=excluded.chunks",
                    (doc_id, folder["id"], key, path.name, stat.st_size, stat.st_mtime, time.time(), len(parts)),
                )
                conn.executemany("INSERT INTO doc_chunks(document_id,ord,title,body) VALUES(?,?,?,?)", [(doc_id, i, path.name, p) for i, p in enumerate(parts)])
            added += 1
        for key, old in known.items():
            if key not in seen:
                with db.tx() as conn:
                    conn.execute("DELETE FROM doc_chunks WHERE document_id=?", (old["id"],))
                    conn.execute("DELETE FROM documents WHERE id=?", (old["id"],))
        total = db.scalar("SELECT COUNT(*) FROM documents WHERE folder_id=?", (folder["id"],))
        db.update("doc_folders", folder["id"], files=total, indexed_at=time.time())
        return {"files": total, "updated": added, "skipped": skipped}

    def _files(self, root: Path):
        from ..security.paths import walk

        count = 0
        for base, dirs, names in walk(root):
            dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith("."))
            here = Path(base).relative_to(root)
            if any(p.lower() in SKIP_DIRS or p.startswith(".") for p in here.parts):
                continue
            for name in sorted(names):
                if name.startswith("."):
                    continue
                path = Path(base) / name
                if path.suffix.lower() in TEXT_TYPES | DOCUMENT_TYPES and self._app.path_policy.allowed(str(path)):
                    count += 1
                    if count > 5000:
                        return
                    yield path

    def search(self, query: str, limit: int = 6) -> list[dict[str, Any]]:
        match = fts_query(query)
        if not match:
            return []
        rows = self._app.db.query(
            "SELECT c.document_id, c.ord, c.title, c.body, d.path FROM doc_chunks c JOIN documents d ON d.id=c.document_id WHERE doc_chunks MATCH ? ORDER BY bm25(doc_chunks, 0, 0, 2.0, 1.0) LIMIT ?",
            (match, limit),
        )
        return [{"title": r["title"], "path": r["path"], "part": r["ord"] + 1, "text": r["body"]} for r in rows if self._app.path_policy.allowed(r["path"])]
