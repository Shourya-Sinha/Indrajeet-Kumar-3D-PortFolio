"""Proposed code changes: prepared as a set, shown as a diff, applied together, and reversible."""

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import time
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.db import dumps, new_id
from ..security.paths import is_within
from ..tools.base import ToolError
from ..tools.extract import is_binary
from ..tools.files import atomic_write, make_diff

if TYPE_CHECKING:
    from ..runtime import Jarvis

MAX_FILES, MAX_CHARS = 40, 2_000_000


def fingerprint(text: str | None) -> str:
    return "" if text is None else hashlib.sha256(text.encode()).hexdigest()


def read_source(path: Path) -> str | None:
    """Text of a source file, or None when it does not exist. Line endings become \\n here and are restored on writing."""
    if not path.exists():
        return None
    if not path.is_file():
        raise ToolError(f"{path.name} is a folder.")
    data = path.read_bytes()
    if len(data) > MAX_CHARS or is_binary(data[:8192]):
        raise ToolError(f"{path.name} is not a text file JARVIS can edit.")
    try:
        return data.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError as exc:
        raise ToolError(f"{path.name} is not saved as UTF-8. Convert it first, so nothing in it gets damaged.") from exc


def write_source(path: Path, text: str) -> None:
    """Keeps the line endings and byte order mark the file had."""
    head = path.read_bytes() if path.exists() else b""
    if head.startswith(b"\xef\xbb\xbf"):
        text = "\ufeff" + text
    crlf = head.count(b"\r\n") > head.count(b"\n") / 2 if head else False
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, text.replace("\n", "\r\n") if crlf else text)


def edit_text(text: str, find: str, replace: str, name: str) -> str:
    """Replace one passage. Tolerates different indentation, which models often get wrong, but never guesses between two places."""
    find, replace = find.replace("\r\n", "\n"), replace.replace("\r\n", "\n")
    count = text.count(find)
    if count == 1:
        return text.replace(find, replace)
    if count > 1:
        raise ToolError(f"The text to replace occurs {count} times in {name}. Include more of the lines around it.")
    lines, wanted = text.split("\n"), find.strip("\n").split("\n")
    stripped = [w.strip() for w in wanted]
    spots = [i for i in range(len(lines) - len(wanted) + 1) if [line.strip() for line in lines[i : i + len(wanted)]] == stripped] if any(stripped) else []
    if len(spots) == 1:
        at = spots[0]
        first = next(i for i, w in enumerate(stripped) if w)
        have, given = _indent(lines[at + first]), _indent(wanted[first])
        new = [have + line[len(given) :] if line.startswith(given) else have + line.lstrip() if line.strip() else line for line in replace.strip("\n").split("\n")]
        return "\n".join([*lines[:at], *(new if replace.strip() else []), *lines[at + len(wanted) :]])
    if len(spots) > 1:
        raise ToolError(f"The text to replace occurs {len(spots)} times in {name}. Include more of the lines around it.")
    key = max(stripped, key=len, default="")
    close = difflib.get_close_matches(key, [line.strip() for line in lines if line.strip()], 1, 0.5)
    hint = ""
    if close:
        at = next(i for i, line in enumerate(lines) if line.strip() == close[0])
        around = "\n".join(lines[max(0, at - 2) : at + 4])
        hint = f" The closest place, around line {at + 1}, reads:\n{around}"
    raise ToolError(f"The text to replace was not found in {name}. Copy it exactly from file_read.{hint}")


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def problems(path: str, text: str) -> str:
    """Why this file cannot work, when that can be told without running anything."""
    try:
        if path.endswith((".py", ".pyi")):
            ast.parse(text)
        elif path.endswith(".json") and not path.endswith(("tsconfig.json", "jsconfig.json", ".code-workspace")) and "/.vscode/" not in f"/{path}":
            json.loads(text)
        elif path.endswith(".toml"):
            tomllib.loads(text)
    except SyntaxError as exc:
        return f"line {exc.lineno}: {exc.msg}"
    except (ValueError, RecursionError) as exc:
        return str(exc)[:200]
    return ""


class ChangeService:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self._db = app.db

    def _path(self, root: Path, raw: str) -> Path:
        path = self._app.path_policy.check(raw, "write", base=root)
        if not is_within(path, root) or path == root:
            raise ToolError(f"{raw} is outside the open project.")
        return path

    def propose(self, project: dict[str, Any], title: str, explanation: str, files: list[dict[str, Any]], *, run_id: str | None = None, finding_id: str = "") -> dict[str, Any]:
        """Nothing in the project is touched here."""
        root = Path(project["path"])
        if not files:
            raise ToolError("The change names no files.")
        if len(files) > MAX_FILES:
            raise ToolError(f"One change can touch at most {MAX_FILES} files. Split it.")
        out: list[dict[str, Any]] = []
        for item in files:
            path = self._path(root, item["path"])
            name = path.relative_to(root).as_posix()
            if any(o["path"] == name for o in out):
                raise ToolError(f"{name} is listed twice. Put all edits of a file into one entry.")
            if ".git" in path.relative_to(root).parts:
                raise ToolError("Files inside .git are never changed this way.")
            before = read_source(path)
            if item.get("delete"):
                if before is None:
                    raise ToolError(f"{name} does not exist.")
                after: str | None = None
            elif item.get("edits"):
                if before is None:
                    raise ToolError(f"{name} does not exist, so there is nothing to edit. Give its complete content instead.")
                after = before
                for edit in item["edits"]:
                    after = edit_text(after, edit["find"], edit["replace"], name)
            else:
                after = (item.get("content") or "").replace("\r\n", "\n")
                if not after.strip():
                    raise ToolError(f"There is no new content for {name}.")
                if before is not None and len(before) > 3000 and len(after) < len(before) * 0.5:
                    raise ToolError(f"The new content for {name} is less than half of the file. Use edits to change parts of it, so nothing gets lost.")
                if not after.endswith("\n"):
                    after += "\n"
            if after == before:
                raise ToolError(f"The change to {name} changes nothing.")
            if after is not None and self._app.secrets.contains_secret(after) and not (before and self._app.secrets.contains_secret(before)):
                raise ToolError(f"The new {name} contains a key or token. Read it from an environment variable instead.")
            if after is not None and (wrong := problems(name, after)) and not (before is not None and problems(name, before)):
                raise ToolError(f"The new {name} would not work: {wrong}. Correct it and propose again.")
            diff = make_diff(before or "", after or "", name, 40_000)
            added = sum(line.startswith("+") and not line.startswith("+++") for line in diff.splitlines())
            removed = sum(line.startswith("-") and not line.startswith("---") for line in diff.splitlines())
            out.append({"path": name, "kind": "delete" if after is None else "create" if before is None else "modify", "before": before, "after": after, "diff": diff, "added": added, "removed": removed})
        if sum(len(o["before"] or "") + len(o["after"] or "") for o in out) > MAX_CHARS * 2:
            raise ToolError("The change is too large. Split it.")
        row = {"id": new_id("chg"), "project_id": project["id"], "run_id": run_id, "title": title.strip()[:200], "explanation": explanation.strip()[:6000], "status": "proposed", "files": dumps(out), "finding_id": finding_id or None, "created_at": time.time()}
        self._db.insert("changesets", row)
        self._app.bus.publish("change.updated", id=row["id"], project_id=project["id"], status="proposed", title=row["title"])
        return self.get(row["id"])

    def get(self, change_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM changesets WHERE id=?", (change_id,))
        if row is None:
            raise ToolError(f"There is no change {change_id}.")
        row["files"] = json.loads(row["files"])
        return row

    def list(self, project_id: str, limit: int = 50) -> list[dict[str, Any]]:
        out = []
        for row in self._db.query("SELECT * FROM changesets WHERE project_id=? ORDER BY created_at DESC LIMIT ?", (project_id, limit)):
            row["files"] = [{k: f[k] for k in ("path", "kind", "added", "removed", "diff")} for f in json.loads(row["files"])]
            out.append(row)
        return out

    def latest(self, project_id: str, status: str) -> str:
        found = self._db.scalar("SELECT id FROM changesets WHERE project_id=? AND status=? ORDER BY coalesce(applied_at, created_at) DESC LIMIT 1", (project_id, status))
        if not found:
            raise ToolError(f"There is no {status} change in this project.")
        return found

    def check(self, change: dict[str, Any], direction: str) -> Path:
        """Raises when the files are not in the state the change was made for."""
        project = self._db.one("SELECT path FROM projects WHERE id=?", (change["project_id"],))
        if project is None:
            raise ToolError("The project of this change was removed.")
        expected = "proposed" if direction == "apply" else "applied"
        if change["status"] != expected and not (direction == "apply" and change["status"] == "reverted"):
            raise ToolError(f"This change is {change['status']}, so it cannot be {'applied' if direction == 'apply' else 'reverted'}.")
        root = Path(project["path"])
        for file in change["files"]:
            now = read_source(self._path(root, file["path"]))
            if fingerprint(now) != fingerprint(file["before" if direction == "apply" else "after"]):
                raise ToolError(f"{file['path']} was changed since then, so nothing was touched. " + ("Read it again and make a new proposal." if direction == "apply" else "Undo it by hand or with git."))
        return root

    def _switch(self, change: dict[str, Any], root: Path, side: str) -> None:
        """Write one side of the change. If a file fails, the ones already written go back."""
        other = "before" if side == "after" else "after"
        done: list[dict[str, Any]] = []
        try:
            for file in change["files"]:
                self._put(self._path(root, file["path"]), file[side])
                done.append(file)
        except OSError as exc:
            for file in reversed(done):
                self._put(self._path(root, file["path"]), file[other])
            raise ToolError(f"{file['path']} could not be written ({exc.strerror or exc}). The other files were put back.") from exc

    @staticmethod
    def _put(path: Path, text: str | None) -> None:
        if text is None:
            path.unlink(missing_ok=True)
        else:
            write_source(path, text)

    def apply(self, change_id: str) -> dict[str, Any]:
        change = self.get(change_id)
        self._switch(change, self.check(change, "apply"), "after")
        self._db.update("changesets", change_id, status="applied", applied_at=time.time(), test_run_id=None)
        self._app.bus.publish("change.updated", id=change_id, project_id=change["project_id"], status="applied", title=change["title"])
        return self.get(change_id)

    def revert(self, change_id: str) -> dict[str, Any]:
        change = self.get(change_id)
        self._switch(change, self.check(change, "revert"), "before")
        self._db.update("changesets", change_id, status="reverted")
        self._app.bus.publish("change.updated", id=change_id, project_id=change["project_id"], status="reverted", title=change["title"])
        return self.get(change_id)

    def reject(self, change_id: str) -> dict[str, Any]:
        change = self.get(change_id)
        if change["status"] != "proposed":
            raise ToolError(f"This change is already {change['status']}.")
        self._db.update("changesets", change_id, status="rejected")
        self._app.bus.publish("change.updated", id=change_id, project_id=change["project_id"], status="rejected", title=change["title"])
        return self.get(change_id)


def full_diff(change: dict[str, Any], limit: int = 60_000) -> str:
    text = "\n".join(f["diff"] for f in change["files"])
    return text if len(text) <= limit else text[:limit] + "\n[... diff shortened ...]"
