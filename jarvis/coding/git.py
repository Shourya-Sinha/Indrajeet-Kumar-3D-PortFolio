"""Git, with fixed arguments. Nothing that a repository names in its own settings is started for reading."""

from __future__ import annotations

import asyncio
import fnmatch
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.process import clean_env
from ..security.levels import PolicyDenied
from ..security.repos import reading_env
from ..tools.base import ToolError

if TYPE_CHECKING:
    from ..runtime import Jarvis

_QUIET = ["-c", "core.pager=cat", "-c", "core.quotepath=off", "-c", "color.ui=never", "--no-optional-locks"]
_REF = re.compile(r"^(?!-)[\w./@^~{}-]{1,200}$")


def installed() -> bool:
    return shutil.which("git") is not None


def check_ref(ref: str) -> str:
    if not _REF.match(ref) or ".." in ref.replace("...", "..").replace("..", "", 1):
        raise ToolError(f"'{ref}' is not a usable commit or branch name.")
    return ref


async def git(app: Jarvis, folder: Path, *args: str, timeout: float = 60, limit: int = 400_000, quiet: bool = True, stdin: bytes | None = None) -> tuple[int, str]:
    exe = shutil.which("git")
    if exe is None:
        raise ToolError("Git is not installed. Get it from git-scm.com.")
    env = clean_env(app.settings.current.terminal.keep_env, {"GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "LC_ALL": "C", **(await asyncio.to_thread(reading_env, folder) if quiet else {})})
    env.pop("GIT_EXTERNAL_DIFF", None)
    result = await app.processes.run([exe, *(_QUIET if quiet else ()), *args], cwd=str(folder), timeout=timeout, env=env, limit=limit, stdin=stdin)
    return result.exit_code if result.exit_code is not None else -1, result.output


async def must(app: Jarvis, folder: Path, *args: str, **options: Any) -> str:
    code, out = await git(app, folder, *args, **options)
    if code != 0:
        text = out.strip().splitlines()
        if any("not a git repository" in line for line in text):
            raise ToolError(f"{folder.name} is not a git repository.")
        raise ToolError(f"Git: {(text[-1] if text else f'exit code {code}')[:300]}")
    return out


async def compare(app: Jarvis, folder: Path, *what: str, path: str = "", limit: int = 400_000) -> str:
    """The output of `git diff` or `git show`, for this folder only and without the files the owner protects."""
    deny = app.settings.current.files.deny_patterns
    opened = [p[1:] for p in deny if p.startswith("!")]
    deferred: list[str] = []
    hidden: list[str] = []
    for p in deny:
        if p.startswith("!"):
            continue
        if any(fnmatch.fnmatchcase(e, p) for e in opened):
            deferred.append(p)  # git cannot exclude a pattern and keep its exceptions; is_sensitive decides below
            continue
        hidden += [f":(exclude,icase,glob)**/{p.strip('/')}{end}" for end in ("", "/**")]
    text = await must(app, folder, what[0], "--no-ext-diff", "--no-textconv", "--relative", *what[1:], "--", path or ".", *hidden, limit=limit)
    if not deferred:
        return text
    parts = re.split(r"(?=^diff --git )", text, flags=re.M)
    return "".join(s for s in parts if not (s.startswith("diff --git ") and (m := re.match(r"diff --git a/.+ b/(.+)$", s.splitlines()[0])) and app.path_policy.is_sensitive(m.group(1))))


async def state(app: Jarvis, folder: Path) -> dict[str, Any] | None:
    """Branch, distance to the remote and changed files. None outside a repository."""
    if not installed():
        return None
    try:
        code, above = await git(app, folder, "rev-parse", "--show-prefix", timeout=20)  # the project can be a folder inside a repository
        code, out = await git(app, folder, "status", "--porcelain=v2", "--branch", "--untracked-files=normal", "-z", "--", ".", timeout=20) if code == 0 else (code, "")
    except PolicyDenied:
        return None
    if code != 0:
        return None
    above = above.rstrip("\r\n")
    info: dict[str, Any] = {"branch": "", "commit": "", "upstream": "", "ahead": 0, "behind": 0, "files": []}
    parts = iter(out.split("\0"))
    for part in parts:
        if part.startswith("# branch.head "):
            info["branch"] = part[14:]
        elif part.startswith("# branch.oid "):
            info["commit"] = part[13:21]
        elif part.startswith("# branch.upstream "):
            info["upstream"] = part[18:]
        elif match := re.match(r"# branch\.ab \+(\d+) -(\d+)", part):
            info["ahead"], info["behind"] = int(match[1]), int(match[2])
        elif part.startswith("? "):
            info["files"].append({"path": part[2:], "state": "new", "staged": False})
        elif part.startswith("u "):
            info["files"].append({"path": part.split(" ", 10)[10], "state": "conflict", "staged": False})
        elif part.startswith(("1 ", "2 ")):
            renamed = part.startswith("2 ")
            fields = part.split(" ", 9 if renamed else 8)
            code_ = fields[1]
            letter = code_[0] if code_[0] != "." else code_[1]
            info["files"].append({"path": fields[-1], "state": {"M": "modified", "A": "added", "D": "deleted", "R": "renamed", "C": "copied", "T": "type changed"}.get(letter, letter), "staged": code_[0] != "."})
            if renamed:
                next(parts, "")  # the old name follows
    for file in info["files"]:
        file["path"] = file["path"].removeprefix(above)
    return info


async def history(app: Jarvis, folder: Path, limit: int = 12, *where: str) -> str:
    return await must(app, folder, "log", f"-n{limit}", "--date=short", "--format=%h %ad %an: %s", *where)


def summary(info: dict[str, Any]) -> str:
    sync = ", ".join(x for x in (f"{info['ahead']} ahead" if info["ahead"] else "", f"{info['behind']} behind" if info["behind"] else "") if x)
    head = f"On {info['branch']}" + (f" ({sync} of {info['upstream']})" if sync else "")
    count = len(info["files"])
    return f"{head}, {f'{count} changed file' + ('s' if count > 1 else '') if count else 'nothing to commit'}"
