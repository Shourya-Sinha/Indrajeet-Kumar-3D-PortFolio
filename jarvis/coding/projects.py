"""The projects the owner works on: opening, understanding, searching and testing them."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections.abc import Callable
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.db import dumps, new_id
from ..core.process import clean_env
from ..security.paths import is_within
from ..tools.base import ToolError
from . import git as g
from .index import CodeIndex
from .stacks import THEN, detect
from .testing import Counts, describe, essence, judge, runnable

if TYPE_CHECKING:
    from ..runtime import Jarvis

_MANIFESTS = {"package.json", "pyproject.toml", "requirements.txt", "setup.py", "manage.py", "pom.xml", "build.gradle", "build.gradle.kts", "pubspec.yaml", "go.mod", "Cargo.toml", "CMakeLists.txt", "Makefile", "composer.json", ".git"}


class ProjectService:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self._db = app.db
        self.index = CodeIndex(app.db, app.path_policy.is_sensitive)
        self._locks: dict[str, asyncio.Lock] = {}
        self._checked: dict[str, float] = {}

    # -- which project ------------------------------------------------------------------------
    @staticmethod
    def _present(row: dict[str, Any]) -> dict[str, Any]:
        row["profile"] = json.loads(row["profile"])
        return row

    def list(self) -> list[dict[str, Any]]:
        active = self._app.settings.current.active_project
        rows = [self._present(r) for r in self._db.query("SELECT * FROM projects ORDER BY opened_at DESC")]
        return [{**r, "active": r["id"] == active, "available": self._app.path_policy.allowed(r["path"]) and Path(r["path"]).is_dir()} for r in rows]

    def get(self, project_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if row is None:
            raise ToolError("There is no such project.")
        return self._present(row)

    def current(self) -> dict[str, Any]:
        project_id = self._app.settings.current.active_project
        row = self._db.one("SELECT * FROM projects WHERE id=?", (project_id,)) if project_id else None
        if row is None:
            names = [p["name"] for p in self.list()] or [p.name for p in self._candidates()[0]]
            raise ToolError("No project is open. Open one first" + (f", for example {', '.join(names[:12])}." if names else ", by the path of its folder."))
        self._app.path_policy.check(row["path"])  # the owner may have withdrawn the folder since
        if not Path(row["path"]).is_dir():
            raise ToolError(f"The folder of the open project is gone: {row['path']}.")
        return self._present(row)

    def _candidates(self) -> tuple[list[Path], list[Path]]:
        """(folders that look like projects, all folders seen), at most two levels below an authorized folder."""
        found: list[Path] = []
        seen: list[Path] = []
        for root, _ in self._app.path_policy.roots():
            level = [root]
            for _depth in range(3):
                seen += level
                below: list[Path] = []
                for folder in level:
                    try:
                        entries = [e for e in os.scandir(folder)]
                    except OSError:
                        continue
                    if any(e.name in _MANIFESTS for e in entries):
                        found.append(folder)
                    else:
                        below += [Path(e.path) for e in entries if e.is_dir(follow_symlinks=False) and not e.name.startswith((".", "$")) and e.name != "node_modules"]
                level = below[:400]
        return found[:60], seen

    def resolve(self, name: str) -> Path:
        """A path, the name of a known project, a folder name, or a language ('my Java project')."""
        text = name.strip().strip("\"'")
        if re.search(r"[\\/]|^~|^[A-Za-z]:", text):
            return self._app.path_policy.check(text)
        low = re.sub(r"^(?:my|the)\s+|\s+(?:project|repo|repository|app)$", "", text.lower())
        known = self.list()
        for test in (lambda p: p["name"].lower() == low, lambda p: low in p["name"].lower()):
            if len(hits := [p for p in known if test(p)]) == 1:
                return self._app.path_policy.check(hits[0]["path"])
        folders, seen = self._candidates()
        exact, part = (lambda p: p.name.lower() == low), (lambda p: low in p.name.lower())
        # A folder that only holds the parts of a project has no build file of its own, so its exact name counts too.
        for match, among in ((exact, folders), (exact, seen), (part, folders)):
            if len(found := [p for p in among if match(p)]) == 1:
                return self._app.path_policy.check(str(found[0]))
        by_stack = [p for p in folders if low in [s.lower() for s in detect(p)["stack"]]]
        if len(by_stack) == 1:
            return self._app.path_policy.check(str(by_stack[0]))
        options = ", ".join(p.name for p in (by_stack or folders)[:12])
        raise ToolError(f"'{name}' fits {'several projects' if by_stack else 'no project'}." + (f" Choose one of: {options}." if options else " Authorize its folder in Settings > Files, then give the path."))

    async def open(self, name: str) -> dict[str, Any]:
        path = await asyncio.to_thread(self.resolve, name)
        if not path.is_dir():
            raise ToolError(f"{path} is not a folder.")
        profile = await asyncio.to_thread(detect, path)
        now = time.time()
        row = self._db.one("SELECT id FROM projects WHERE path=?", (str(path),))
        if row:
            self._db.update("projects", row["id"], profile=dumps(profile), opened_at=now)
            project_id = row["id"]
        else:
            project_id = new_id("prj")
            self._db.insert("projects", {"id": project_id, "name": path.name, "path": str(path), "profile": dumps(profile), "created_at": now, "opened_at": now})
        self._app.settings.update({"active_project": project_id})
        self._remember(project_id, path.name, profile)
        self._app.bus.publish("project.opened", id=project_id, name=path.name)
        self._app.spawn(self.fresh(project_id, force=True), "project index")
        return self.get(project_id)

    def _remember(self, project_id: str, name: str, profile: dict[str, Any]) -> None:
        """The basic architecture stays in memory, so every agent knows it without looking again."""
        memory = self._app.memory
        plain = lambda t: re.sub(r"[^\w./ -]", "_", t)[:60]  # noqa: E731  names of a downloaded project end up in every later request
        parts = [f"{plain(u['folder']) or 'root'}: {', '.join([u['language'], *u['frameworks'], *u['stores']])} ({u['manager']})" for u in profile["units"][:8]]
        if not parts:
            return
        text = f"Project {plain(name)} consists of " + "; ".join(parts) + "."
        old = [m for m in memory.list("architecture", project_id) if m["source"] == "project scan"]
        if old and old[0]["content"] == text:
            return
        for entry in old:
            memory.delete(entry["id"])
        memory.add("architecture", text, title=name, scope=project_id, source="project scan")

    def close(self) -> None:
        self._app.settings.update({"active_project": None})
        self._app.bus.publish("project.opened", id=None, name="")

    def forget(self, project_id: str) -> None:
        """Removes what JARVIS knows about the project. Its files stay as they are."""
        if self._app.settings.current.active_project == project_id:
            self.close()
        self.index.remove(project_id)
        self._db.execute("DELETE FROM changesets WHERE project_id=?", (project_id,))
        self._db.execute("DELETE FROM test_runs WHERE project_id=?", (project_id,))
        self._db.execute("DELETE FROM projects WHERE id=?", (project_id,))

    # -- understanding ------------------------------------------------------------------------
    async def fresh(self, project_id: str, *, force: bool = False) -> dict[str, Any] | None:
        """Keeps the index in step with the files. Cheap when nothing changed.

        A search always sees the files as they were when it was asked for. Searches that wait side by side share one check.
        """
        asked = time.monotonic()
        async with self._locks.setdefault(project_id, asyncio.Lock()):
            if not force and self._checked.get(project_id, -1.0) >= asked:
                return None
            began = time.monotonic()
            project = self.get(project_id)
            result = await asyncio.to_thread(self.index.update, project_id, Path(project["path"]))
            self._checked[project_id] = began
            self._app.metrics.record("project.index_ms", result["ms"])
            self._app.bus.publish("project.indexed", id=project_id, **result)
            return result

    async def overview(self, project: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        root = Path(project["path"])
        profile = await asyncio.to_thread(detect, root)
        if profile != project["profile"]:
            self._db.update("projects", project["id"], profile=dumps(profile))
            self._remember(project["id"], project["name"], profile)
        await self.fresh(project["id"])
        state = await g.state(self._app, root)
        languages = self._db.query("SELECT language, count(*) files, sum(lines) lines FROM code_files WHERE project_id=? GROUP BY language ORDER BY lines DESC LIMIT 8", (project["id"],))
        folders = self._db.query("SELECT CASE WHEN instr(path,'/') THEN substr(path,1,instr(path,'/')-1) ELSE '.' END folder, count(*) files FROM code_files WHERE project_id=? GROUP BY folder ORDER BY files DESC LIMIT 20", (project["id"],))
        lines = [f"Project {project['name']} at {root}"]
        for u in profile["units"]:
            stack = ", ".join([u["language"], *u["frameworks"], *u["stores"]])
            lines.append(f"- {u['folder'] or '(root)'}: {stack}; {u['manager']}; tests: {' '.join(Path(a).name if os.sep in a else a for a in u['test']) or 'no test command found'}")
        if not profile["units"]:
            lines.append("No known build files were found.")
        for kind, paths in profile["extras"].items():
            lines.append(f"{kind.capitalize()}: {', '.join(paths[:6])}")
        lines.append("Code: " + ", ".join(f"{r['language']} {r['files']} files, {r['lines']} lines" for r in languages))
        lines.append("Folders: " + ", ".join(f"{r['folder']} ({r['files']})" for r in folders))
        lines.append("Git: " + (g.summary(state) if state else "not a git repository"))
        readme = next((p for p in ("README.md", "readme.md", "README.rst", "README.txt", "README") if (root / p).is_file()), "")
        if readme:
            head = (root / readme).read_text(encoding="utf-8", errors="replace")[:1200].strip()
            lines.append(f"{readme} begins:\n{head}")
        return "\n".join(lines), {"project": {k: project[k] for k in ("id", "name", "path")}, "profile": profile, "languages": languages, "folders": folders, "git": state}

    def finder(self, project: dict[str, Any]) -> Callable[[str], str | None]:
        """Maps a file named in a stack trace to a path in the project."""
        root = Path(project["path"])
        paths = [r["path"] for r in self._db.query("SELECT path FROM code_files WHERE project_id=?", (project["id"],))]
        lower = {p.lower(): p for p in paths}

        def find(raw: str) -> str | None:
            text = raw.replace("\\", "/").removeprefix("webpack:///").removeprefix("./")
            if os.path.isabs(raw) and is_within(Path(raw), root):
                return lower.get(Path(os.path.relpath(raw, root)).as_posix().lower())
            parts = [p for p in text.lower().split("/") if p not in ("", ".", "..")]
            for start in range(len(parts)):  # the longest matching tail wins
                tail = "/".join(parts[start:])
                hits = [p for low, p in lower.items() if low == tail or low.endswith("/" + tail)]
                if len(hits) == 1:
                    return hits[0]
                if hits:
                    return None
            return None

        return find

    # -- testing ------------------------------------------------------------------------------
    def unit(self, project: dict[str, Any], folder: str, task: str) -> dict[str, Any]:
        """The part of the project to run a task for. Several candidates are an error, not a guess."""
        units = [u for u in detect(Path(project["path"]))["units"] if u[task]]
        wanted = folder.strip().strip("/\\").replace("\\", "/")
        if wanted:
            units = [u for u in units if u["folder"] == wanted] or [u for u in units if wanted in (u["language"].lower(), *map(str.lower, u["frameworks"]))]
        if not units:
            raise ToolError(f"No {task} command is known for {wanted or 'this project'}. " + ("Add tests or a test script first, or use terminal_run." if task == "test" else "Use terminal_run."))
        if len(units) > 1 and not wanted and units[0]["folder"] != "":
            raise ToolError(f"This project has several parts with a {task} command: {', '.join(u['folder'] or '(root)' for u in units)}. Name one as folder.")
        return units[0]

    async def run_task(self, project: dict[str, Any], unit: dict[str, Any], task: str, *, only: str = "", timeout: float = 900, run_id: str | None = None, on_output: Callable[[str], None] | None = None) -> dict[str, Any]:
        root = Path(project["path"])
        folder = root / unit["folder"]
        words = [*unit[task], *(narrow(unit, only) if task == "test" else [])]
        steps = [list(step) for is_then, step in groupby(words, THEN.__eq__) if not is_then]
        for step in steps:
            if runnable(step) is None:
                raise ToolError(f"{step[0]} is not installed or not on the PATH.")
        env = clean_env(self._app.settings.current.terminal.keep_env, {"CI": "1", "FORCE_COLOR": "0", "GIT_TERMINAL_PROMPT": "0"})
        started, text = time.time(), ""
        for step in steps:
            left = max(1.0, timeout - (time.time() - started))
            result = await self._app.processes.run(runnable(step) or step, cwd=str(folder), timeout=left, env=env, on_output=on_output, limit=400_000)
            text += result.output
            if result.exit_code != 0:
                break
        output, took = self._app.secrets.redact(text), (time.time() - started) * 1000
        if task == "test":
            status, counts = await asyncio.to_thread(judge, unit["parser"], result.exit_code, result.timed_out, output, folder)
        else:
            status, counts = ("timeout" if result.timed_out else "passed" if result.exit_code == 0 else "failed"), Counts()
        row = {
            "id": new_id("tst"), "project_id": project["id"], "run_id": run_id, "command": " ".join(words), "status": status, "passed": counts.passed, "failed": counts.failed,
            "skipped": counts.skipped, "exit_code": result.exit_code, "output": output[-60_000:], "started_at": started, "duration_ms": took,
        }  # fmt: skip
        self._db.insert("test_runs", row)
        if task == "test":
            self._db.execute("UPDATE changesets SET test_run_id=? WHERE project_id=? AND status='applied' AND test_run_id IS NULL", (row["id"], project["id"]))
            summary = describe(status, counts)
        else:
            summary = {"passed": f"The {task} finished without errors", "failed": f"The {task} failed (exit code {result.exit_code})", "timeout": f"The {task} took too long and was stopped"}[status]
        self._app.bus.publish("tests.finished", **{k: row[k] for k in ("id", "project_id", "status", "passed", "failed", "skipped", "duration_ms")}, task=task)
        return {**row, "summary": summary, "failures": counts.failures[:40], "essence": essence(output)}

    def test_runs(self, project_id: str, limit: int = 20) -> list[dict[str, Any]]:
        return self._db.query("SELECT id, command, status, passed, failed, skipped, exit_code, started_at, duration_ms FROM test_runs WHERE project_id=? ORDER BY started_at DESC LIMIT ?", (project_id, limit))


def narrow(unit: dict[str, Any], only: str) -> list[str]:
    """Arguments that limit a test run to one file or name."""
    if not only:
        return []
    if not re.fullmatch(r"[\w./\\:#*\[\] -]{1,200}", only) or only.startswith("-"):
        raise ToolError("Give a test file or a test name.")
    parser = unit["parser"]
    if parser == "pytest":
        return [only] if "/" in only or only.endswith(".py") or "::" in only else ["-k", only]
    if parser == "maven":
        return [f"-Dtest={only}"]
    if parser == "gradle":
        return ["--tests", only]
    if parser == "go":
        return ["-run", only]
    if parser == "dart":
        return [only] if "/" in only or only.endswith(".dart") else ["--name", only]
    if parser == "dotnet":
        return ["--filter", only]
    if parser == "ctest":
        return ["-R", only]
    if parser == "phpunit":
        return ["--filter", only]
    return ["--", only] if parser == "node" and unit["manager"] == "npm" and "--" not in unit["test"] else [only]
