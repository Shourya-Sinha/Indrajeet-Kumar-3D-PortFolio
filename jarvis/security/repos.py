"""Programs that a repository names in its own Git settings.

Git runs them while it only reads. The folder of a downloaded archive can bring a .git whose settings start any
program as soon as somebody asks for the status or looks at a difference. So JARVIS switches them off when it reads.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from ..core.process import clean_env
from .levels import PolicyDenied
from .paths import is_network_path

_ALWAYS = (("core.fsmonitor", "false"), ("diff.autoRefreshIndex", "false"), ("core.pager", "cat"), ("safe.bareRepository", "explicit"))
_LFS = r"git-lfs (?:(?:clean|smudge)(?: --skip)? -- %f|filter-process(?: --skip)?)\s*$"  # known and harmless
# Names of settings that can start a program or lead to other files, wherever they stand.
_STARTS = re.compile(rf"(?:^|\])[ \t]*(?:clean|smudge|process|textconv|command|external|program|fsmonitor|worktree|path)[ \t]*(?:=(?![ \t]*(?:{_LFS}|(?:true|false)\s*$))|$)", re.I | re.M)


def _repository(folder: Path) -> tuple[Path, Path] | None:
    """(its folder, its .git folder). In a second work tree or a submodule, .git is a file that points to the real one."""
    for base in (folder, *folder.parents):
        git = base / ".git"
        if git.is_file():
            target = git.read_text(encoding="utf-8", errors="replace")[:4000].partition("gitdir:")[2].strip()
            if not target or is_network_path(target):
                raise OSError("a .git that leads nowhere sensible")
            git = base / target
            shared = git / "commondir"
            if shared.is_file():
                git = git / shared.read_text(encoding="utf-8", errors="replace").strip()[:1000]
        if git.is_dir():
            return base, git
    return None


def names_programs(folder: Path) -> bool:
    """Whether the repository's own settings could start something. The owner's settings for all repositories do not count."""
    try:
        found = _repository(folder)
        text = "\n".join(file.read_text(encoding="utf-8", errors="replace")[:500_000] for name in ("config", "config.worktree") if found and (file := found[1] / name).is_file())
    except OSError:
        return True
    return bool(_STARTS.search(text))


def reading_env(folder: Path) -> dict[str, str]:
    """Environment for a Git, or a program that calls Git, which only reads: nothing the repository names is started."""
    pairs = list(_ALWAYS)
    if names_programs(folder) and (git := shutil.which("git")):
        done = subprocess.run(
            [git, "config", "--list", "--includes", "--show-scope", "-z"], cwd=folder, capture_output=True, timeout=20, check=False, env=clean_env(),
            stdin=subprocess.DEVNULL, creationflags=0x08000000 if os.name == "nt" else 0,
        )  # fmt: skip
        parts = done.stdout.decode("utf-8", "replace").split("\0")
        for scope, entry in zip(parts[::2], parts[1::2], strict=False):
            key, _, value = entry.partition("\n")
            kind = key.lower()
            if scope not in ("local", "worktree"):
                continue
            if match := re.fullmatch(r"filter\.(.+)\.(clean|smudge|process)", key, re.I | re.S):
                if not re.fullmatch(_LFS, value):
                    pairs += [(key, ""), (f"filter.{match[1]}.required", "false")]
            elif re.fullmatch(r"diff\..+\.textconv", kind, re.S):
                pairs.append((key, "cat"))
            elif kind == "gpg.program" or re.fullmatch(r"gpg\..+\.program", kind, re.S):
                pairs.append((key, "gpg"))
            elif kind == "core.worktree" and not _is_its_own_folder(folder, value):
                raise PolicyDenied("The settings of this repository point to files outside its own folder (core.worktree), so JARVIS does not use Git here.")
    env = {"GIT_CONFIG_COUNT": str(len(pairs)), "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "PAGER": "cat"}
    for number, (key, value) in enumerate(pairs):
        env |= {f"GIT_CONFIG_KEY_{number}": key, f"GIT_CONFIG_VALUE_{number}": value}
    return env


def _ask(folder: Path, args: list[str], seconds: float) -> tuple[int, list[str]] | None:
    """Names that Git lists, without starting anything the repository names."""
    git = shutil.which("git")
    if git is None:
        return None
    try:
        done = subprocess.run(
            [git, "-c", "core.quotepath=off", *args], cwd=folder, capture_output=True, timeout=seconds, check=False, env=clean_env(extra=reading_env(folder)),
            stdin=subprocess.DEVNULL, creationflags=0x08000000 if os.name == "nt" else 0,
        )  # fmt: skip
    except (OSError, ValueError, PolicyDenied, subprocess.TimeoutExpired):
        return None
    return done.returncode, [name for part in done.stdout.decode("utf-8", "replace").split("\0") if (name := part.strip("\r\n"))]


def hooks(folder: Path) -> list[str]:
    """Programs of the repository that Git starts by itself when something is committed."""
    try:
        found = _repository(folder)
        if found is None:
            return []
        text = (found[1] / "config").read_text(encoding="utf-8", errors="replace")[:500_000] if (found[1] / "config").is_file() else ""
        own = re.search(r"^[ \t]*hooksPath[ \t]*=[ \t]*(.+?)[ \t]*$", text, re.I | re.M)
        if own and is_network_path(own[1]):
            return [own[1]]
        place = found[0] / own[1].strip('"') if own else found[1] / "hooks"
        names = ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit")
        return [n for n in names if (place / n).is_file()] if place.is_dir() else []
    except OSError:
        return []


def git_files(folder: Path, *which: str) -> list[str] | None:
    """The files Git knows in this folder. None when it cannot be asked."""
    done = _ask(folder, ["ls-files", "-z", *which], 60)
    return done[1] if done and done[0] == 0 else None


def shown_files(folder: Path, sub: str, rest: list[str]) -> list[str] | None:
    """The files a Git command that only reads would show, found by the same command with names only. None when that is not known."""
    ask = ["-l", "-z"] if sub == "grep" else ["--name-only", "-z", "--no-ext-diff", "--no-textconv", *([] if sub in ("diff", "stash show") else ["--format="])]
    done = _ask(folder, [*sub.split(), *ask, *rest], 15)
    return done[1] if done and done[0] in (0, 1) else None  # 1: a search without a match


def top_folder(folder: Path) -> Path:
    """Where the names of a comparison start: the folder of the repository."""
    found = _repository(folder)
    return found[0] if found else folder


def _is_its_own_folder(folder: Path, value: str) -> bool:
    """core.worktree counts from the .git folder. In a submodule it leads back to the submodule, which is fine."""
    found = _repository(folder)
    return found is not None and not is_network_path(value) and (found[1] / value).resolve() == found[0].resolve()
