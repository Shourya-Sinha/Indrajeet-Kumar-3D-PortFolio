"""File tools. Every path goes through the path policy, every change keeps a copy for undo."""

from __future__ import annotations

import asyncio
import difflib
import hashlib
import os
import re
import shutil
import tempfile
import time
from itertools import islice
from pathlib import Path
from typing import Literal

from pydantic import Field

from ..core.db import dumps
from ..core.trash import discard, final_because, size_of
from ..security.levels import WRITE, Assessment, Level, PolicyDenied
from ..security.paths import is_link, starts_by_itself, walk
from ..security.untrusted import warning_signs
from .base import Params, Tool, ToolContext, ToolError, ToolResult
from .extract import DOCUMENT_TYPES, decode, encoding_of, extract_text, is_binary

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "target", ".next", ".nuxt", ".gradle", ".idea", ".dart_tool",
    "$recycle.bin", "system volume information", ".cache", ".pytest_cache", ".mypy_cache", ".ruff_cache", "coverage",
}  # fmt: skip


class SearchParams(Params):
    query: str = Field(description="Words to look for", min_length=1, max_length=200)
    where: Literal["name", "content"] = Field("name", description="Search file names or file contents")
    folder: str = Field("", description="Folder to search; empty searches all authorized folders")
    limit: int = Field(30, ge=1, le=200)


class PathParams(Params):
    path: str = Field(description="File or folder path")


class ReadParams(PathParams):
    start_line: int = Field(1, ge=1)
    max_lines: int = Field(400, ge=1, le=5000)


class WriteParams(PathParams):
    content: str
    overwrite: bool = Field(False, description="Must be true to replace an existing file")


class EditParams(PathParams):
    old_text: str = Field(description="Exact text to replace; must occur once", min_length=1)
    new_text: str


class MoveParams(Params):
    source: str
    destination: str = Field(description="New full path, or an existing folder")


class OrganizeParams(PathParams):
    by: Literal["type", "month"] = "type"
    apply: bool = Field(False, description="false only shows the plan")


class UndoParams(Params):
    change_id: str = Field("", description="Empty undoes the most recent file change")


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024  # type: ignore[assignment]
    return ""


def make_diff(before: str, after: str, name: str, limit: int = 12_000) -> str:
    lines = difflib.unified_diff(before.splitlines(), after.splitlines(), f"a/{name}", f"b/{name}", lineterm="")
    text = "\n".join(lines)
    return text if len(text) <= limit else text[:limit] + "\n[... diff shortened ...]"


def atomic_write(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Write next to the target, then swap, so a crash never leaves half a file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".jarvis-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text.encode(encoding))
        if path.exists():
            shutil.copymode(path, tmp)
        elif os.name == "posix":
            os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except PermissionError as exc:
        raise ToolError(f"{path.name} cannot be changed. It is read-only, or another program has it open.") from exc
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _like_before(path: Path, text: str) -> str:
    """The encoding the file has, when it can hold the new text."""
    encoding = encoding_of(path.read_bytes())
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        return "utf-8"
    return encoding


def read_text_exact(path: Path, max_bytes: int = 5_000_000) -> str:
    """Text with its original line endings, for editing."""
    if path.stat().st_size > max_bytes:
        raise ToolError(f"{path.name} is too large to edit ({_size(path.stat().st_size)}).")
    data = path.read_bytes()
    if is_binary(data[:8192]):
        raise ToolError(f"{path.name} is a binary file and cannot be edited as text.")
    try:
        return data.decode(encoding_of(data))
    except UnicodeDecodeError as exc:
        raise ToolError(f"{path.name} is saved in a way JARVIS does not know, so editing could damage it.") from exc


# -- undo log -------------------------------------------------------------------------------------


def remember_change(ctx: ToolContext, kind: str, entries: list[dict]) -> None:
    """Record how to reverse a change. File contents are copied before they are touched."""
    log = ctx.app.db.kv_get("file_changes", [])
    log.append({"id": ctx.call_id, "at": time.time(), "kind": kind, "entries": entries})
    for old in log[:-100]:
        shutil.rmtree(ctx.app.paths.backups / "files" / old["id"], ignore_errors=True)
    ctx.app.db.kv_set("file_changes", log[-100:])


def _content_id(path: Path) -> str:
    """To notice, before an undo, that somebody else has changed the file since."""
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def keep_copy(ctx: ToolContext, path: Path) -> str:
    folder = ctx.app.paths.backups / "files" / ctx.call_id
    folder.mkdir(parents=True, exist_ok=True)
    copy = folder / f"{len(list(folder.iterdir()))}-{path.name}"
    shutil.copy2(path, copy)
    return str(copy)


# -- reading --------------------------------------------------------------------------------------


def _names(text: str) -> str:
    """Names of files are not the owner's words when they read like orders; a website can choose the name of a download."""
    return "file names" if warning_signs(text) else ""


def _walk(root: Path, app, deadline: float):
    for folder, dirs, files in walk(root):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(".")]
        for name in files:
            path = Path(folder) / name
            if not app.path_policy.is_sensitive(str(path)) and (not is_link(path) or app.path_policy.allowed(str(path))):
                yield path
        if time.monotonic() > deadline:
            return


async def file_search(p: SearchParams, ctx: ToolContext) -> ToolResult:
    policy = ctx.app.path_policy
    roots = [policy.check(p.folder)] if p.folder else [r for r, _ in policy.roots()]
    if not roots:
        raise ToolError("No folders are authorized yet. Add one in Settings > Files.")
    words = [w for w in re.split(r"\s+", p.query.lower()) if w]

    def search() -> tuple[list[dict], bool]:
        deadline = time.monotonic() + 20
        hits: list[dict] = []
        for root in roots:
            for path in _walk(root, ctx.app, deadline):
                if p.where == "name":
                    if all(w in path.name.lower() for w in words):
                        try:
                            stat = path.stat()
                        except OSError:
                            continue  # deleted in the meantime, or a link that leads nowhere
                        hits.append({"path": str(path), "size": stat.st_size, "modified": stat.st_mtime})
                else:
                    try:
                        if path.stat().st_size > 2_000_000:
                            continue
                        data = path.read_bytes()
                    except OSError:
                        continue
                    if is_binary(data[:4096]):
                        continue
                    for number, line in enumerate(decode(data).splitlines(), 1):
                        if all(w in line.lower() for w in words):
                            hits.append({"path": str(path), "line": number, "text": line.strip()[:200]})
                            break
                if len(hits) >= p.limit:
                    return hits, True
        return hits, time.monotonic() > deadline

    hits, partial = await asyncio.to_thread(search)
    lines = [f"{h['path']}:{h['line']}: {h['text']}" if "line" in h else f"{h['path']} ({_size(h['size'])})" for h in hits]
    summary = f"Found {len(hits)} file{'s' if len(hits) != 1 else ''} for '{p.query}'" + (" (more may exist)" if partial else "")
    found = "\n".join(lines)
    return ToolResult(summary, f"{summary}\n{found}", {"hits": hits, "partial": partial}, untrusted="text in your files" if hits and p.where == "content" else _names(found), private="your file names" if p.where == "name" else "your files")


async def file_list(p: PathParams, ctx: ToolContext) -> ToolResult:
    folder = ctx.app.path_policy.check(p.path or ".")
    if not folder.is_dir():
        raise ToolError(f"{folder} is not a folder.")

    def scan() -> list[dict]:
        out = []
        for entry in os.scandir(folder):
            try:
                stat = entry.stat(follow_symlinks=False)
                out.append({"name": entry.name, "dir": entry.is_dir(), "size": stat.st_size, "modified": stat.st_mtime})
            except OSError:
                continue
        return sorted(out, key=lambda e: (not e["dir"], e["name"].lower()))

    entries = await asyncio.to_thread(scan)
    lines = [f"{e['name']}/" if e["dir"] else f"{e['name']} ({_size(e['size'])})" for e in entries[:300]]
    summary, found = f"{folder}: {len(entries)} items", "\n".join(lines)
    return ToolResult(summary, f"{summary}\n{found}", {"path": str(folder), "entries": entries[:1000]}, untrusted=_names(found), private="your file names")


async def file_read(p: ReadParams, ctx: ToolContext) -> ToolResult:
    path = ctx.app.path_policy.check(p.path)
    if not path.is_file():
        raise ToolError(f"{path} does not exist." if not path.exists() else f"{path} is not a file.")
    limit = ctx.app.settings.current.files.max_read_kb * 1024
    text = await asyncio.to_thread(extract_text, path, limit)
    lines = text.splitlines()
    part = lines[p.start_line - 1 : p.start_line - 1 + p.max_lines]
    more = len(lines) > p.start_line - 1 + len(part) or (path.stat().st_size > limit and path.suffix.lower() not in DOCUMENT_TYPES)
    summary = f"Read {path.name} (lines {p.start_line}-{p.start_line - 1 + len(part)} of {len(lines)})"
    content = "\n".join(part) + (f"\n[continues; ask for start_line={p.start_line + len(part)}]" if more else "")
    return ToolResult(summary, content, {"path": str(path), "lines": len(lines), "more": more}, untrusted=f"file {path.name}", private=f"the file {path.name}")


# -- changing -------------------------------------------------------------------------------------


def _assess_write(p: WriteParams, ctx: ToolContext) -> Assessment:
    path = ctx.app.path_policy.check(p.path, "write")
    exists = path.exists()
    if exists and path.is_dir():
        raise ToolError(f"{path} is a folder.")
    if exists and not p.overwrite:
        raise ToolError(f"{path.name} already exists. Set overwrite to true to replace it, or choose another name.")
    before = ""
    if exists:
        try:
            before = read_text_exact(path)
        except ToolError:
            before = "[binary or very large file]"
    verb = "Replace" if exists else "Create"
    return Assessment(
        Level.ELEVATED, f"{verb} {path.name}", str(path), _key(path), frozenset({WRITE}),
        detail={"diff": make_diff(before, p.content, path.name, 60_000), "overwrites": exists}, ask=_later(path) or ("it replaces an existing file" if exists else ""),
    )  # fmt: skip


def _later(path: Path) -> str:
    return "what is in this file runs by itself later, for example when you sign in or open a terminal" if starts_by_itself(path) else ""


def _key(path: Path) -> str:
    return "" if starts_by_itself(path) else f"write:{path.parent}"


async def file_write(p: WriteParams, ctx: ToolContext) -> ToolResult:
    path = ctx.app.path_policy.check(p.path, "write")

    def work() -> bool:
        existed = path.exists()
        entry = {"path": str(path), "copy": keep_copy(ctx, path) if existed else None}
        path.parent.mkdir(parents=True, exist_ok=True)
        encoding = _like_before(path, p.content) if existed else "utf-8"
        atomic_write(path, p.content, encoding)
        remember_change(ctx, "write", [{**entry, "after": _content_id(path)}])
        if path.read_bytes() != p.content.encode(encoding):
            raise ToolError("The file was written but reading it back gave different content.")
        return existed

    existed = await asyncio.to_thread(work)
    return ToolResult(f"{'Replaced' if existed else 'Created'} {path} ({_size(path.stat().st_size)})", data={"path": str(path), "change_id": ctx.call_id})


def _edited(p: EditParams, path: Path) -> tuple[str, str]:
    before = read_text_exact(path)
    old, new = p.old_text, p.new_text
    if "\r\n" in before and "\r\n" not in old:
        old, new = old.replace("\n", "\r\n"), new.replace("\r\n", "\n").replace("\n", "\r\n")
    count = before.count(old)
    if count != 1:
        raise ToolError("That text is not in the file." if count == 0 else f"That text occurs {count} times. Include more surrounding lines.")
    return before, before.replace(old, new, 1)


def _assess_edit(p: EditParams, ctx: ToolContext) -> Assessment:
    path = ctx.app.path_policy.check(p.path, "write")
    if not path.is_file():
        raise ToolError(f"{path} does not exist.")
    before, after = _edited(p, path)
    return Assessment(Level.ELEVATED, f"Edit {path.name}", str(path), _key(path), frozenset({WRITE}), detail={"diff": make_diff(before, after, path.name, 60_000)}, ask=_later(path))


async def file_edit(p: EditParams, ctx: ToolContext) -> ToolResult:
    path = ctx.app.path_policy.check(p.path, "write")

    def work() -> str:
        before, after = _edited(p, path)
        entry = {"path": str(path), "copy": keep_copy(ctx, path)}
        atomic_write(path, after, _like_before(path, after))
        remember_change(ctx, "edit", [{**entry, "after": _content_id(path)}])
        return make_diff(before, after, path.name)

    diff = await asyncio.to_thread(work)
    return ToolResult(f"Edited {path}", f"Edited {path}\n{diff}", {"path": str(path), "diff": diff, "change_id": ctx.call_id})


def _destination(p: MoveParams, ctx: ToolContext) -> tuple[Path, Path]:
    source = ctx.app.path_policy.check(p.source, "write")
    if not source.exists():
        raise ToolError(f"{source} does not exist.")
    bare = not re.search(r"[\\/]", p.destination)
    target = ctx.app.path_policy.check(p.destination, "write", base=source.parent if bare else None)
    if target.is_dir() and target != source:
        target = ctx.app.path_policy.check(str(target / source.name), "write")
    if target.exists() and target != source and not _same_file(source, target):
        raise ToolError(f"{target} already exists. Nothing was moved.")
    if source.is_dir():
        hidden = _protected_inside(source, ctx)
        if hidden and any(not ctx.app.path_policy.is_sensitive(str(target / h.relative_to(source))) for h in hidden):
            raise PolicyDenied(f"{source.name} contains {hidden[0].name}, which would no longer be protected at its new place.")
    return source, target


def _protected_inside(folder: Path, ctx: ToolContext) -> list[Path]:
    found = (Path(base, name) for base, _, files in walk(folder) for name in files if ctx.app.path_policy.is_sensitive(os.path.join(base, name)))
    return list(islice(found, 50))


def _same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)  # a rename that only changes letter case on Windows
    except OSError:
        return False


def _assess_move(p: MoveParams, ctx: ToolContext) -> Assessment:
    source, target = _destination(p, ctx)
    verb = "Rename" if source.parent == target.parent else "Move"
    return Assessment(Level.ELEVATED, f"{verb} {source.name} to {target.name if verb == 'Rename' else target}", str(source), "" if starts_by_itself(target) else f"write:{source.parent}", frozenset({WRITE}), ask=_later(target))


async def file_move(p: MoveParams, ctx: ToolContext) -> ToolResult:
    source, target = _destination(p, ctx)

    def work() -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        remember_change(ctx, "move", [{"from": str(source), "to": str(target)}])

    await asyncio.to_thread(work)
    return ToolResult(f"Moved {source.name} to {target}", data={"path": str(target), "change_id": ctx.call_id})


async def folder_create(p: PathParams, ctx: ToolContext) -> ToolResult:
    path = ctx.app.path_policy.check(p.path, "write")
    if path.exists():
        return ToolResult(f"{path} already exists")
    path.mkdir(parents=True)
    remember_change(ctx, "mkdir", [{"path": str(path)}])
    return ToolResult(f"Created the folder {path}", data={"path": str(path), "change_id": ctx.call_id})


def _assess_mkdir(p: PathParams, ctx: ToolContext) -> Assessment:
    path = ctx.app.path_policy.check(p.path, "write")
    return Assessment(Level.ELEVATED, f"Create folder {path.name}", str(path), f"write:{path.parent}", frozenset({WRITE}))


def _assess_delete(p: PathParams, ctx: ToolContext) -> Assessment:
    path = ctx.app.path_policy.check(p.path, "write")
    if not path.exists():
        raise ToolError(f"{path} does not exist.")
    if any(path == root for root, _ in ctx.app.path_policy.roots()):
        return Assessment(Level.CRITICAL, f"Delete {path}", str(path), deny="An authorized folder itself cannot be deleted by JARVIS.")
    if final := final_because(path, size_of(path)):
        raise ToolError(f"{final}, so nobody could bring {path.name} back. JARVIS deletes only what can be recovered. Delete it yourself if you are sure.")
    detail: dict = {"recoverable": "Moved to the Recycle Bin"}
    if path.is_dir():
        count = sum(len(files) for _, _, files in walk(path))
        detail["files_inside"] = count
        summary = f"Delete the folder {path.name} and the {count} files in it"
    else:
        detail["size"] = _size(path.stat().st_size)
        summary = f"Delete {path.name}"
    return Assessment(Level.CRITICAL, summary, str(path), effects=frozenset({WRITE}), detail=detail, confirm_phrase=f"delete {path.name}")


async def file_delete(p: PathParams, ctx: ToolContext) -> ToolResult:
    path = ctx.app.path_policy.check(p.path, "write")
    try:
        arrived = await asyncio.to_thread(discard, path)
    except Exception as exc:  # never fall back to a hard delete
        raise ToolError(f"{path.name} could not be moved to the Recycle Bin, so nothing was deleted: {exc}") from exc
    if path.exists():
        raise ToolError(f"{path} is still there after the delete request.")
    if not arrived:
        return ToolResult(f"Deleted {path.name}, but it is not in the Recycle Bin", data={"path": str(path), "recoverable": False})
    return ToolResult(f"Moved {path.name} to the Recycle Bin", data={"path": str(path), "recoverable": True})


_GROUPS = {
    "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".heic", ".tiff", ".ico"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".epub"},
    "Spreadsheets": {".xls", ".xlsx", ".csv", ".ods"}, "Presentations": {".ppt", ".pptx", ".odp"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"}, "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"}, "Installers": {".exe", ".msi", ".msix", ".apk", ".dmg"},
    "Code": {".py", ".js", ".ts", ".java", ".c", ".cpp", ".html", ".css", ".json", ".sql", ".ipynb", ".dart", ".kt"},
}  # fmt: skip


def _plan(p: OrganizeParams, ctx: ToolContext) -> tuple[Path, list[tuple[Path, Path]]]:
    folder = ctx.app.path_policy.check(p.path, "write" if p.apply else "read")
    if not folder.is_dir():
        raise ToolError(f"{folder} is not a folder.")
    moves, taken = [], set()
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.name.startswith(".") or path.name.lower() == "desktop.ini" or ctx.app.path_policy.is_sensitive(str(path)):
            continue
        if p.by == "type":
            group = next((g for g, types in _GROUPS.items() if path.suffix.lower() in types), "Other")
        else:
            group = time.strftime("%Y-%m", time.localtime(path.stat().st_mtime))
        target, n = folder / group / path.name, 2
        while target.exists() or target in taken:
            target = folder / group / f"{path.stem} ({n}){path.suffix}"
            n += 1
        taken.add(target)
        moves.append((path, target))
    return folder, moves


def _assess_organize(p: OrganizeParams, ctx: ToolContext) -> Assessment:
    folder, moves = _plan(p, ctx)
    if not p.apply:
        return Assessment(Level.READ, f"Plan how to organize {folder.name}", str(folder))
    listing = "\n".join(f"{a.name} -> {b.parent.name}/{b.name}" for a, b in moves[:300])
    return Assessment(Level.ELEVATED, f"Move {len(moves)} files in {folder.name} into subfolders", str(folder), effects=frozenset({WRITE}), detail={"plan": listing}, ask="it moves many files")


async def folder_organize(p: OrganizeParams, ctx: ToolContext) -> ToolResult:
    folder, moves = await asyncio.to_thread(_plan, p, ctx)
    listing = "\n".join(f"{a.name} -> {b.parent.name}/{b.name}" for a, b in moves[:300])
    if not p.apply or not moves:
        return ToolResult(f"{len(moves)} files in {folder.name} would move into subfolders", f"Plan, nothing moved yet:\n{listing}", {"moves": len(moves)}, private="your file names")
    done: list[dict] = []
    try:
        for source, target in moves:
            target.parent.mkdir(exist_ok=True)
            await asyncio.to_thread(shutil.move, str(source), str(target))
            done.append({"from": str(source), "to": str(target)})
    finally:  # also after a stop, so a half-finished job can be undone
        if done:
            remember_change(ctx, "move", done)
    return ToolResult(f"Moved {len(done)} files in {folder.name} into subfolders", f"Done:\n{listing}", {"moves": len(done), "change_id": ctx.call_id}, private="your file names")


def _find_change(p: UndoParams, ctx: ToolContext) -> dict:
    log = ctx.app.db.kv_get("file_changes", [])
    change = next((c for c in reversed(log) if not p.change_id or c["id"] == p.change_id), None)
    if change is None:
        raise ToolError("There is no recorded file change to undo.")
    return change


def _changed_since(change: dict) -> str:
    """The first file whose content is no longer what JARVIS left there."""
    for entry in change["entries"]:
        if entry.get("after") and os.path.isfile(entry["path"]) and _content_id(Path(entry["path"])) != entry["after"]:
            return entry["path"]
    return ""


def _assess_undo(p: UndoParams, ctx: ToolContext) -> Assessment:
    change = _find_change(p, ctx)
    first = change["entries"][0]
    target = first.get("path") or first.get("to") or ""
    if edited := _changed_since(change):
        raise ToolError(f"{Path(edited).name} was changed after JARVIS wrote it. Undoing would lose that, so nothing was done.")
    return Assessment(Level.ELEVATED, f"Undo the last {change['kind']} ({len(change['entries'])} item{'s' if len(change['entries']) > 1 else ''})", target, effects=frozenset({WRITE}), detail={"change": dumps(change["entries"][:50])})


async def file_undo(p: UndoParams, ctx: ToolContext) -> ToolResult:
    change = _find_change(p, ctx)
    policy = ctx.app.path_policy

    def work() -> int:
        done = 0
        if edited := _changed_since(change):
            raise ToolError(f"{Path(edited).name} was changed after JARVIS wrote it. Undoing would lose that, so nothing was done.")
        for entry in reversed(change["entries"]):
            if "to" in entry:
                source, target = policy.check(entry["to"], "write"), policy.check(entry["from"], "write")
                if source.exists() and not target.exists():
                    shutil.move(str(source), str(target))
                    done += 1
                    if source.parent != target.parent and not any(source.parent.iterdir()):
                        source.parent.rmdir()
            elif change["kind"] == "mkdir":
                folder = policy.check(entry["path"], "write")
                if folder.is_dir() and not any(folder.iterdir()):
                    folder.rmdir()
                    done += 1
            else:
                path = policy.check(entry["path"], "write")
                if entry["copy"]:
                    shutil.copy2(entry["copy"], path)
                elif path.exists():
                    if final := final_because(path, size_of(path)):
                        raise ToolError(f"{final}, so {path.name} was not deleted. Do it yourself if you are sure.")
                    discard(path)
                done += 1
        return done

    done = await asyncio.to_thread(work)
    ctx.app.db.kv_set("file_changes", [c for c in ctx.app.db.kv_get("file_changes", []) if c["id"] != change["id"]])
    if not done:
        raise ToolError("Nothing could be undone; the files have changed since then.")
    return ToolResult(f"Undid the last {change['kind']} ({done} item{'s' if done > 1 else ''})")


def tools() -> list[Tool]:
    common = {"category": "files", "method": "in process"}
    listing = {"type": "object", "properties": {"hits": {"type": "array"}, "partial": {"type": "boolean"}}}
    changed = {"type": "object", "properties": {"path": {"type": "string"}, "change_id": {"type": "string"}}}
    return [
        Tool("file_search", "Search files", "Find files by name or by text inside them, in the authorized folders.", SearchParams, Level.READ, file_search, timeout_s=30, returns=listing, **common),
        Tool("file_list", "List a folder", "List the files and folders in a folder.", PathParams, Level.READ, file_list, **common),
        Tool("file_read", "Read a file", "Read text from a file, PDF, Word, Excel or PowerPoint document.", ReadParams, Level.READ, file_read, timeout_s=60, **common),
        Tool("file_write", "Write a file", "Create a text file, or replace one when overwrite is true.", WriteParams, Level.ELEVATED, file_write, assess=_assess_write, returns=changed, **common),
        Tool("file_edit", "Edit a file", "Replace one exact piece of text in a file.", EditParams, Level.ELEVATED, file_edit, assess=_assess_edit, returns=changed, **common),
        Tool("file_move", "Move or rename", "Move or rename a file or folder. Never overwrites.", MoveParams, Level.ELEVATED, file_move, assess=_assess_move, timeout_s=300, returns=changed, **common),
        Tool("folder_create", "Create a folder", "Create a folder.", PathParams, Level.ELEVATED, folder_create, assess=_assess_mkdir, returns=changed, **common),
        Tool("folder_organize", "Organize a folder", "Sort loose files into subfolders by type or month. Shows a plan unless apply is true.", OrganizeParams, Level.ELEVATED, folder_organize, assess=_assess_organize, timeout_s=300, **common),
        Tool("file_delete", "Delete", "Move a file or folder to the Recycle Bin.", PathParams, Level.CRITICAL, file_delete, assess=_assess_delete, timeout_s=120, **common),
        Tool("file_undo", "Undo a file change", "Undo the last change JARVIS made to files.", UndoParams, Level.ELEVATED, file_undo, assess=_assess_undo, timeout_s=120, **common),
    ]  # fmt: skip
