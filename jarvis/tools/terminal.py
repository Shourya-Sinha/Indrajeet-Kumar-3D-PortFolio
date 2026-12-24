"""Terminal tool. The permission level comes from what the command does, not from the tool."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import Field

from ..core.process import clean_env
from ..security.commands import classify
from ..security.levels import EGRESS, EXEC, WRITE, Assessment, Level, PolicyDenied
from ..security.repos import reading_env
from .base import Params, Tool, ToolContext, ToolError, ToolResult

if TYPE_CHECKING:
    from ..runtime import Jarvis


class RunParams(Params):
    command: str = Field(description="One command line", min_length=1, max_length=8000)
    folder: str = Field("", description="Working folder; empty uses the open project")
    timeout_s: float | None = Field(None, ge=1, le=3600, description="Only for commands that need longer")


def find_shell(choice: str) -> tuple[str, str] | None:
    """(kind, executable) of the shell to use."""
    order = {"auto": ["powershell", "pwsh", "cmd"] if sys.platform == "win32" else ["bash", "sh"]}.get(choice, [choice])
    for name in order:
        if exe := shutil.which(name):
            return name, exe
    return None


def shell_argv(kind: str, exe: str, command: str) -> list[str]:
    if kind in ("powershell", "pwsh"):
        script = f"[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; {command}\nif ($LASTEXITCODE) {{ exit $LASTEXITCODE }}"
        return [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script]
    if kind == "cmd":
        return [exe, "/d", "/s", "/c", command]
    if kind == "bash":
        return [exe, "--noprofile", "--norc", "-c", command]
    return [exe, "-c", command]


def working_folder(app: Jarvis, raw: str) -> Path:
    if raw:
        folder = app.path_policy.check(raw)
        if not folder.is_dir():
            raise ToolError(f"{folder} is not a folder.")
        return folder
    if project := app.active_project_path():
        return project
    if default := app.path_policy.default_dir():
        return default
    neutral = app.paths.home / "scratch"  # no folder is authorized yet: start somewhere empty
    neutral.mkdir(exist_ok=True)
    return neutral


async def assess(p: RunParams, ctx: ToolContext) -> Assessment:
    app = ctx.app
    folder = working_folder(app, p.folder)
    shell = find_shell(app.settings.current.terminal.shell)
    verdict = await asyncio.to_thread(classify, p.command, app.path_policy, shell[0] if shell else "", folder)  # may look through folders
    if verdict.deny:
        raise PolicyDenied(verdict.deny)
    effects = {EXEC, WRITE} if verdict.level > Level.NORMAL else set()
    origin = ""
    if verdict.network:
        effects.add(EGRESS)
        origin = "an address in the command"
    short = p.command if len(p.command) <= 120 else p.command[:117] + "..."
    return Assessment(
        verdict.level, f"Run: {short}", str(folder), f"cmd:{p.command.strip()} in {folder}", frozenset(effects), origin,
        {"command": p.command, "folder": str(folder), "why": verdict.reason},
        confirm_phrase=f"run {verdict.head}",
    )  # fmt: skip


async def terminal_run(p: RunParams, ctx: ToolContext) -> ToolResult:
    app = ctx.app
    config = app.settings.current.terminal
    shell = find_shell(config.shell)
    if shell is None:
        raise ToolError(f"The shell '{config.shell}' is not installed.")
    folder = working_folder(app, p.folder)
    limit = p.timeout_s or config.default_timeout_s
    extra = {"GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "PAGER": "cat", "NoDefaultCurrentDirectoryInExePath": "1"}  # cmd: no programs from the folder itself
    if (await asyncio.to_thread(classify, p.command, app.path_policy, shell[0], folder)).level <= Level.NORMAL:  # not approved by the owner
        extra |= await asyncio.to_thread(reading_env, folder)
    result = await app.processes.run(
        shell_argv(*shell, p.command), cwd=str(folder), timeout=limit, env=clean_env(config.keep_env, extra),
        on_output=ctx.output,
    )  # fmt: skip
    output = app.secrets.redact(result.output.rstrip())
    data = {"exit_code": result.exit_code, "output": output, "folder": str(folder), "shell": shell[0], "truncated": result.truncated}
    if result.timed_out:
        return ToolResult(f"The command was stopped after {limit:.0f} s", f"Stopped after {limit:.0f} s.\n{output}", data, ok=False, untrusted="terminal output", private="terminal output")
    ok = result.exit_code == 0
    summary = "The command finished" if ok else f"The command failed with exit code {result.exit_code}"
    return ToolResult(summary, f"exit code {result.exit_code}\n{output or '(no output)'}", data, ok=ok, untrusted="terminal output", private="terminal output")


def _available(app: Jarvis) -> tuple[bool, str]:
    config = app.settings.current.terminal
    if not config.enabled:
        return False, "The terminal is turned off in Settings > Permissions."
    if find_shell(config.shell) is None:
        return False, f"The shell '{config.shell}' is not installed."
    return True, ""


def tools() -> list[Tool]:
    shell = "PowerShell" if os.name == "nt" else "bash"
    returns = {"type": "object", "properties": {"exit_code": {"type": "integer"}, "output": {"type": "string"}}}
    return [
        Tool("terminal_run", "Run a command", f"Run one {shell} command and return its real output. Reading commands run directly; anything else asks the owner.",
             RunParams, Level.ELEVATED, terminal_run, "terminal", "child process", assess, 130, _available, returns=returns),
    ]  # fmt: skip
