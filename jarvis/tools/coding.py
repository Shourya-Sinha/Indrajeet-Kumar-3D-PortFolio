"""Coding tools: open and search a project, propose and apply changes, run its tests, git and review."""

from __future__ import annotations

import asyncio
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from ..coding import git as g
from ..coding.changes import full_diff
from ..coding.index import language_of
from ..coding.review import hints, is_test, number_diff, parse_diff
from ..coding.traces import error_line, locate
from ..core.process import clean_env
from ..security.levels import EGRESS, EXEC, WRITE, Assessment, Level, PolicyDenied
from ..security.repos import git_files, hooks, reading_env
from .base import NoParams, Params, Tool, ToolContext, ToolError, ToolResult

if TYPE_CHECKING:
    from ..runtime import Jarvis


class OpenParams(Params):
    project: str = Field(description="Folder path, project name, or a language such as 'Java'", min_length=1, max_length=400)


class SearchParams(Params):
    query: str = Field(description="Text, a symbol name, or a few words that describe the code", min_length=2, max_length=300)
    kind: Literal["any", "text", "symbol", "file"] = "any"
    folder: str = Field("", description="Only below this folder")


class Edit(Params):
    find: str = Field(description="Exact existing text, occurs once", min_length=1)
    replace: str


class FileChange(Params):
    path: str
    edits: list[Edit] = Field(default_factory=list, description="For existing files")
    content: str = Field("", description="Complete content, for new files")
    delete: bool = False


class ProposeParams(Params):
    title: str = Field(min_length=3, max_length=200)
    explanation: str = Field(description="What is wrong or missing, and why this solves it", min_length=10, max_length=6000)
    files: list[FileChange] = Field(min_length=1, max_length=40)
    finding: str = Field("", description="ID of the security finding this fixes")


class ChangeParams(Params):
    change_id: str = Field("", description="Empty means the latest")


class TestParams(Params):
    task: Literal["test", "build", "lint"] = "test"
    folder: str = Field("", description="Part of the project, if it has several")
    only: str = Field("", description="One test file or test name")


class GitParams(Params):
    what: Literal["status", "log", "diff", "branches", "show", "blame"] = "status"
    ref: str = Field("", description="Commit or branch, for log, diff and show")
    path: str = ""
    limit: int = Field(15, ge=1, le=100)


class CommitParams(Params):
    message: str = Field(min_length=3, max_length=2000)
    paths: list[str] = Field(default_factory=list, description="Empty commits all changed files")


class ReviewParams(Params):
    target: str = Field("changes", description="changes, staged, branch, a commit, a range, a file path, or 'pr 12'", max_length=200)
    focus: Literal["all", "bugs", "performance", "queries", "security"] = "all"


class TraceParams(Params):
    trace: str = Field(description="The error output or stack trace", min_length=10, max_length=60_000)


def _private(project: dict[str, Any]) -> str:
    return f"the code of {project['name']}"


# -- opening and searching ------------------------------------------------------------------------


async def project_open(p: OpenParams, ctx: ToolContext) -> ToolResult:
    project = await ctx.app.projects.open(p.project)
    text, data = await ctx.app.projects.overview(project)
    return ToolResult(f"Opened the project {project['name']}: {', '.join(project['profile']['stack'][:6]) or 'no known build files'}", text, data, untrusted=f"project {project['name']}", private=_private(project))


async def project_overview(_p: NoParams, ctx: ToolContext) -> ToolResult:
    project = ctx.app.projects.current()
    text, data = await ctx.app.projects.overview(project)
    return ToolResult(f"{project['name']}: {', '.join(project['profile']['stack'][:6]) or 'unknown stack'}", text, data, untrusted=f"project {project['name']}", private=_private(project))


async def code_search(p: SearchParams, ctx: ToolContext) -> ToolResult:
    app = ctx.app
    project = app.projects.current()
    await app.projects.fresh(project["id"])
    index, pid = app.projects.index, project["id"]

    def work() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        symbols = index.symbols(pid, p.query.strip(), 12) if p.kind in ("any", "symbol") and len(p.query) < 80 else []
        files = index.files(pid, p.query) if p.kind == "file" else []
        hits = index.text(pid, p.query, 40, p.folder) if p.kind in ("any", "text") else []
        return symbols, files, hits

    symbols, files, hits = await asyncio.to_thread(work)
    lines = [f"{s['path']}:{s['line']}: {s['kind']} {s['name']}" for s in symbols]
    lines += [f"{f['path']} ({f['language']}, {f['lines']} lines)" for f in files]
    lines += [f"{h['path']}:{h['line']}: {h['text']}" for h in hits]
    count = len(lines)
    return ToolResult(f"Found {count} place{'s' if count != 1 else ''} for '{p.query}' in {project['name']}", "\n".join(lines) or "Nothing matches. Try other words.", {"symbols": symbols, "files": files, "hits": hits}, untrusted=f"project {project['name']}", private=_private(project))


async def trace_read(p: TraceParams, ctx: ToolContext) -> ToolResult:
    project = ctx.app.projects.current()
    await ctx.app.projects.fresh(project["id"])
    places = await asyncio.to_thread(locate, p.trace, ctx.app.projects.finder(project))
    root = Path(project["path"])
    parts = [f"Error: {error_line(p.trace)}"]
    for place in places[:6]:
        path = ctx.app.path_policy.check(place["path"], base=root)
        code = path.read_text(encoding="utf-8", errors="replace").split("\n")
        first = max(1, place["line"] - 6)
        parts.append(f"{place['path']}:{place['line']} {place['name']}\n" + "\n".join(f"{'>' if n == place['line'] else ' '}{n:>5} {code[n - 1]}" for n in range(first, min(len(code), place["line"] + 6) + 1)))
    if not places:
        parts.append("No line of this trace belongs to the open project.")
    return ToolResult(f"Found {len(places)} place{'s' if len(places) != 1 else ''} in {project['name']} for this error", "\n\n".join(parts), {"error": error_line(p.trace), "places": places}, untrusted=f"project {project['name']}", private=_private(project))


# -- changing -------------------------------------------------------------------------------------


async def change_propose(p: ProposeParams, ctx: ToolContext) -> ToolResult:
    project = ctx.app.projects.current()
    change = await asyncio.to_thread(ctx.app.changes.propose, project, p.title, p.explanation, [f.model_dump() for f in p.files], run_id=ctx.who.run_id, finding_id=p.finding)
    listed = ", ".join(f"{f['path']} (+{f['added']} -{f['removed']})" for f in change["files"])
    text = f"Change {change['id']} is prepared, nothing was written yet: {listed}. Call change_apply to ask the owner.\n{full_diff(change, 6000)}"
    return ToolResult(f"Prepared a change: {change['title']} ({len(change['files'])} file{'s' if len(change['files']) > 1 else ''})", text, {"change_id": change["id"], "files": [{k: f[k] for k in ("path", "kind", "added", "removed")} for f in change["files"]]}, private=_private(project))


def _assess_apply(p: ChangeParams, ctx: ToolContext) -> Assessment:
    changes = ctx.app.changes
    change = changes.get(p.change_id or changes.latest(ctx.app.projects.current()["id"], "proposed"))
    root = changes.check(change, "apply")
    deleted = [f["path"] for f in change["files"] if f["kind"] == "delete"]
    return Assessment(
        Level.ELEVATED, f"Apply the change: {change['title']}", str(root), "" if deleted else f"apply:{root}", frozenset({WRITE}),
        detail={"why": change["explanation"], "diff": full_diff(change), "files": [f["path"] for f in change["files"]]}, ask=f"it deletes {', '.join(deleted[:5])}" if deleted else "",
    )  # fmt: skip


async def change_apply(p: ChangeParams, ctx: ToolContext) -> ToolResult:
    changes = ctx.app.changes
    change = await asyncio.to_thread(changes.apply, p.change_id or changes.latest(ctx.app.projects.current()["id"], "proposed"))
    names = ", ".join(f["path"] for f in change["files"])
    return ToolResult(f"Applied: {change['title']}. Changed: {names}", f"Applied change {change['id']} to {names}. It is untested until project_test has run.", {"change_id": change["id"], "files": [f["path"] for f in change["files"]]})


def _assess_revert(p: ChangeParams, ctx: ToolContext) -> Assessment:
    changes = ctx.app.changes
    change = changes.get(p.change_id or changes.latest(ctx.app.projects.current()["id"], "applied"))
    root = changes.check(change, "revert")
    return Assessment(Level.ELEVATED, f"Undo the change: {change['title']}", str(root), effects=frozenset({WRITE}), detail={"files": [f["path"] for f in change["files"]]})


async def change_revert(p: ChangeParams, ctx: ToolContext) -> ToolResult:
    changes = ctx.app.changes
    change = await asyncio.to_thread(changes.revert, p.change_id or changes.latest(ctx.app.projects.current()["id"], "applied"))
    return ToolResult(f"Undid the change: {change['title']}", data={"change_id": change["id"]})


# -- testing --------------------------------------------------------------------------------------


def _assess_test(p: TestParams, ctx: ToolContext) -> Assessment:
    project = ctx.app.projects.current()
    unit = ctx.app.projects.unit(project, p.folder, p.task)
    command = " ".join(unit[p.task])
    folder = str(Path(project["path"]) / unit["folder"])
    verb = {"test": "Run the tests of", "build": "Build", "lint": "Check the style of"}[p.task]
    return Assessment(
        Level.ELEVATED, f"{verb} {project['name']}", folder, f"{p.task}:{folder}", frozenset({EXEC}),
        detail={"command": command + (f" ({p.only})" if p.only else ""), "folder": folder, "why": "This runs the project's own code with your user account."},
    )  # fmt: skip


async def project_test(p: TestParams, ctx: ToolContext) -> ToolResult:
    projects = ctx.app.projects
    project = projects.current()
    unit = projects.unit(project, p.folder, p.task)
    result = await projects.run_task(project, unit, p.task, only=p.only, run_id=ctx.who.run_id, on_output=ctx.output)
    failures = "\n".join(f"- {f}" for f in result["failures"])
    text = f"{result['summary']} ({result['duration_ms'] / 1000:.1f} s, command: {result['command']})" + (f"\nFailing:\n{failures}" if failures else "") + (f"\nOutput:\n{result['essence']}" if result["status"] != "passed" else "")
    data = {k: result[k] for k in ("id", "status", "passed", "failed", "skipped", "exit_code", "command", "failures")}
    return ToolResult(result["summary"], text, data, ok=result["status"] in ("passed", "no_tests", "unclear"), untrusted="test output", private=_private(project))


# -- git and review -------------------------------------------------------------------------------


async def git_info(p: GitParams, ctx: ToolContext) -> ToolResult:
    app = ctx.app
    project = app.projects.current()
    root = Path(project["path"])
    inside = app.path_policy.check(p.path, base=root).relative_to(root).as_posix() if p.path else ""
    path = ["--", inside] if inside else []
    ref = [g.check_ref(p.ref)] if p.ref else []
    data: dict[str, Any] = {}
    if p.what == "status":
        state = await g.state(app, root)
        if state is None:
            raise ToolError(f"{project['name']} is not a git repository, or git is not installed.")
        text = g.summary(state) + "".join(f"\n{f['state']}{' (staged)' if f['staged'] else ''}: {f['path']}" for f in state["files"][:200])
        return ToolResult(g.summary(state), text, state, untrusted=f"project {project['name']}", private=_private(project))
    if p.what == "log":
        text = await g.history(app, root, p.limit, *ref, *path)
        summary = f"The last {len(text.splitlines())} commits"
    elif p.what == "branches":
        text = await g.must(app, root, "branch", "-a", "--sort=-committerdate", "--format=%(HEAD) %(refname:short) %(committerdate:short) %(contents:subject)")
        summary = f"{len(text.splitlines())} branches"
    elif p.what == "blame":
        if not path:
            raise ToolError("Name the file to show who changed which line.")
        text = await g.must(app, root, "blame", "--date=short", *ref, *path)
        summary = f"Line history of {p.path}"
    elif p.what == "show":
        text = await g.compare(app, root, "show", "--stat", "--patch", *(ref or ["HEAD"]), path=inside)
        summary = f"Commit {p.ref or 'HEAD'}"
    else:
        text = await g.compare(app, root, "diff", *(ref or ["HEAD"]), path=inside)
        summary = f"Changes against {p.ref or 'the last commit'}: {len(parse_diff(text))} files"
    data["text"] = text[:60_000]
    return ToolResult(summary, app.secrets.redact(text[:30_000]) or "Nothing.", data, untrusted=f"project {project['name']}", private=_private(project))


async def _assess_commit(p: CommitParams, ctx: ToolContext) -> Assessment:
    project = ctx.app.projects.current()
    state = await g.state(ctx.app, Path(project["path"]))
    if state is None:
        raise ToolError(f"{project['name']} is not a git repository, or git is not installed.")
    files = [f["path"] for f in state["files"]]
    if any(f.endswith("/") for f in files):  # a new folder stands for all files in it, and one of them may be protected
        files = [f for f in files if not f.endswith("/")] + (await asyncio.to_thread(git_files, Path(project["path"]), "-o", "--exclude-standard") or [])
    chosen = [f for f in dict.fromkeys(files) if not p.paths or any(w.strip("/") in ("", ".") or f == w or f.startswith(w.rstrip("/") + "/") for w in p.paths)]
    if not chosen:
        raise ToolError("There is nothing to commit." if not files else f"None of these files has changes: {', '.join(p.paths[:5])}.")
    secret = [f for f in chosen if ctx.app.path_policy.is_sensitive(f)]
    if secret:
        raise ToolError(f"{secret[0]} is a protected file and is never committed. Add it to .gitignore.")
    detail = {"message": p.message, "files": chosen[:60], "branch": state["branch"]}
    if starts := hooks(Path(project["path"])):
        detail["why"] = f"Git also starts programs of this repository: {', '.join(starts)}."
    return Assessment(Level.ELEVATED, f"Commit {len(chosen)} file{'s' if len(chosen) > 1 else ''} on {state['branch']}", project["path"], effects=frozenset({WRITE, EXEC}), detail=detail)


async def git_commit(p: CommitParams, ctx: ToolContext) -> ToolResult:
    app = ctx.app
    project = app.projects.current()
    root = Path(project["path"])
    if app.secrets.contains_secret(p.message):
        raise ToolError("The commit message contains a key or token.")
    if (await g.git(app, root, "rev-parse", "-q", "--verify", "MERGE_HEAD"))[0] == 0:
        raise ToolError("A merge is not finished here. Finish it with Git first.")
    paths = [app.path_policy.check(w, base=root).relative_to(root).as_posix() for w in p.paths] or ["."]
    await g.must(app, root, "add", "--all", "--", *paths, quiet=False)
    names = (await g.must(app, root, "diff", "--cached", "--name-only", "--relative", "-z", "--", *paths)).split("\0")
    staged = await g.must(app, root, "diff", "--cached", "--no-ext-diff", "--no-textconv", "--", *paths, limit=2_000_000)
    added = "\n".join(line for line in staged.splitlines() if line.startswith("+"))
    problem = next((f"{n} is a protected file and is never committed." for n in names if n and app.path_policy.is_sensitive(n)), "") or ("The changes contain a key or token, so nothing was committed. Remove it first." if app.secrets.contains_secret(added) else "")
    if problem:
        await g.git(app, root, "reset", "-q", "--", *paths)
        raise ToolError(problem)
    # Only what the owner saw is committed, not what somebody had staged elsewhere before.
    await g.must(app, root, "commit", "-m", p.message, "--", *paths, quiet=False, timeout=300)
    head = (await g.must(app, root, "log", "-1", "--format=%h %s")).strip()
    return ToolResult(f"Committed {head}", data={"commit": head.split(" ", 1)[0]})


def _pull_request(target: str) -> str:
    """'pr 12', '#12' or '12'. A longer number may be a commit."""
    match = re.fullmatch(r"(?:(?:pr|pull request)\s*#?(\d+)|#(\d+)|(\d{1,5}))", target.strip(), re.I)
    return next((g for g in match.groups() if g), "") if match else ""


def _assess_review(p: ReviewParams, ctx: ToolContext) -> Assessment:
    if _pull_request(p.target):
        return Assessment(Level.READ, f"Review {p.target}", ctx.app.projects.current()["path"], effects=frozenset({EGRESS}), origin="the project's code host")
    return Assessment(Level.READ, f"Review {p.target}", ctx.app.projects.current()["path"])


async def _default_branch(app: Jarvis, root: Path) -> str:
    code, out = await g.git(app, root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if code == 0 and out.strip():
        return out.strip()
    for name in ("main", "master", "develop"):
        if (await g.git(app, root, "rev-parse", "--verify", "-q", name))[0] == 0:
            return name
    raise ToolError("The main branch of this repository is not known. Give a range such as main...feature.")


def _names_a_file(app: Jarvis, root: Path, word: str) -> bool:
    """Asked of the path policy first: merely looking for a file on a network share would sign in there."""
    try:
        return app.path_policy.resolve(word, root).is_file()
    except (PolicyDenied, OSError, ValueError):
        return False


async def _diff_for(app: Jarvis, root: Path, target: str) -> tuple[str, str]:
    context, plain = "--unified=6", ["diff", "--no-ext-diff", "--no-textconv", "--unified=6"]
    word = target.strip()
    if number := _pull_request(word):
        exe = shutil.which("gh")
        if exe is None:
            raise ToolError("Reviewing a pull request needs the GitHub command line tool (cli.github.com), signed in.")
        result = await app.processes.run([exe, "pr", "diff", number, "--color=never"], cwd=str(root), timeout=60, limit=2_000_000, env=clean_env(extra=await asyncio.to_thread(reading_env, root)))
        if result.exit_code:
            raise ToolError(f"The pull request could not be read: {result.output.strip()[-300:]}")
        parts = re.split(r"(?m)^(?=diff --git )", result.output)
        return "".join(part for part in parts if not any(app.path_policy.is_sensitive(name) for name in re.findall(r"(?m)^(?:diff --git |--- |\+\+\+ |rename (?:from|to) )(.+)", part))), f"pull request {number}"
    if word in ("", "changes", "working tree"):
        has_commits = (await g.git(app, root, "rev-parse", "--verify", "-q", "HEAD"))[0] == 0
        diff = await g.compare(app, root, "diff", context, "HEAD" if has_commits else "--cached", limit=2_000_000)
        state = await g.state(app, root)
        for file in [f["path"] for f in (state or {"files": []})["files"] if f["state"] == "new" and not f["path"].endswith("/")][:20]:
            if language_of(file) and not app.path_policy.is_sensitive(file):
                diff += (await g.git(app, root, *plain, "--no-index", "--", "/dev/null", file, limit=200_000))[1]
        return diff, "your uncommitted changes"
    if word == "staged":
        return await g.compare(app, root, "diff", context, "--cached", limit=2_000_000), "the staged changes"
    if word == "branch":
        base = await _default_branch(app, root)
        return await g.compare(app, root, "diff", context, f"{base}...HEAD", limit=2_000_000), f"this branch compared with {base}"
    if _names_a_file(app, root, word):
        path = app.path_policy.check(word, base=root)
        return (await g.git(app, root, *plain, "--no-index", "--", "/dev/null", path.relative_to(root).as_posix(), limit=600_000))[1], word
    ref = g.check_ref(word)
    if ".." in ref:
        return await g.compare(app, root, "diff", context, ref, limit=2_000_000), ref
    return await g.compare(app, root, "show", "-m", "--first-parent", "--format=", context, ref, limit=2_000_000), f"commit {ref}"


async def code_review(p: ReviewParams, ctx: ToolContext) -> ToolResult:
    app = ctx.app
    project = app.projects.current()
    root = Path(project["path"])
    diff, label = await _diff_for(app, root, p.target)
    changed = parse_diff(diff)
    if not changed:
        return ToolResult(f"There is nothing to review in {label}", private=_private(project))

    def look() -> list[dict[str, Any]]:
        found = []
        for name, lines in changed.items():
            if app.path_policy.is_sensitive(name) or not (root / name).is_file():
                continue
            text = (root / name).read_text(encoding="utf-8", errors="replace")
            found += [{"path": name, "line": n, "focus": focus, "message": m} for n, focus, m in hints(text, language_of(name), p.focus, lines)]
            if p.focus in ("all", "security"):
                from ..seclab.rules import scan_text

                found += [{"path": name, "line": f.line, "focus": "security", "message": f"{f.title} ({f.severity})"} for f in scan_text(name, text) if f.line in lines]
        return found

    spots = await asyncio.to_thread(look)
    code = [f for f in changed if language_of(f) and not is_test(f) and language_of(f) not in ("Markdown", "JSON", "YAML", "Text", "TOML")]
    untested = bool(code) and not any(is_test(f) for f in changed)
    lines = [f"Reviewing {label}: {len(changed)} files, {sum(len(v) for v in changed.values())} added lines."]
    if untested:
        lines.append("No test file is part of this change.")
    if spots:
        lines.append("Places to check (pattern matches, not verdicts):\n" + "\n".join(f"- {s['path']}:{s['line']} {s['message']}" for s in spots[:40]))
    ask = {
        "all": "bugs, broken edge cases, security, performance, missing tests, unclear names", "bugs": "wrong logic, edge cases, error handling, races", "performance": "work done repeatedly, blocking calls, memory, needless rendering",
        "queries": "queries in loops, missing indexes and limits, transactions, injection", "security": "input that reaches queries, commands, files or HTML; missing checks of permission; secrets",
    }[p.focus]
    lines.append(f"Look for: {ask}. Report only what you can point to, as path:line, most serious first, with a concrete fix.\n\nDiff (numbers are new lines):\n{app.secrets.redact(number_diff(diff))}")
    return ToolResult(f"Collected {len(changed)} changed files of {label} for review" + (f", {len(spots)} places to check" if spots else ""), "\n".join(lines), {"files": sorted(changed), "spots": spots, "untested": untested}, untrusted=f"project {project['name']}", private=_private(project))


def tools() -> list[Tool]:
    common: dict[str, Any] = {"category": "coding", "method": "in process"}
    child: dict[str, Any] = {"category": "coding", "method": "child process"}
    changed = {"type": "object", "properties": {"change_id": {"type": "string"}, "files": {"type": "array"}}}
    tested = {"type": "object", "properties": {"status": {"type": "string"}, "passed": {"type": "integer"}, "failed": {"type": "integer"}, "skipped": {"type": "integer"}}}
    return [
        Tool("project_open", "Open a project", "Open a code project to work on.", OpenParams, Level.NORMAL, project_open, timeout_s=120, **common),
        Tool("project_overview", "Project overview", "What the open project is made of: stack, folders, test commands, git state.", NoParams, Level.READ, project_overview, timeout_s=120, **common),
        Tool("code_search", "Search code", "Find text, symbols or files in the open project.", SearchParams, Level.READ, code_search, timeout_s=120, **common),
        Tool("trace_read", "Read a stack trace", "Show the project's own code behind an error or stack trace.", TraceParams, Level.READ, trace_read, timeout_s=60, **common),
        Tool("change_propose", "Prepare a change", "Prepare a change of one or more files as a diff. Writes nothing yet.", ProposeParams, Level.NORMAL, change_propose, timeout_s=60, returns=changed, **common),
        Tool("change_apply", "Apply a change", "Ask the owner to apply a prepared change.", ChangeParams, Level.ELEVATED, change_apply, assess=_assess_apply, repeatable=False, timeout_s=60, returns=changed, **common),
        Tool("change_revert", "Undo a change", "Undo an applied change completely.", ChangeParams, Level.ELEVATED, change_revert, assess=_assess_revert, repeatable=False, timeout_s=60, returns=changed, **common),
        Tool("project_test", "Run tests", "Run the project's tests, build or style check and return the real result.", TestParams, Level.ELEVATED, project_test, assess=_assess_test, timeout_s=920, returns=tested, **child),
        Tool("git_info", "Read git", "Git status, history, diff, branches, one commit, or line history.", GitParams, Level.READ, git_info, timeout_s=70, **child),
        Tool("git_commit", "Commit", "Commit changed files with a message.", CommitParams, Level.ELEVATED, git_commit, assess=_assess_commit, repeatable=False, timeout_s=320, **child),
        Tool("code_review", "Collect a review", "Collect a diff with line numbers and suspicious places, to review it.", ReviewParams, Level.READ, code_review, assess=_assess_review, timeout_s=90, **child),
    ]  # fmt: skip
