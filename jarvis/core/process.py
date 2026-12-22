"""Run child processes with a scrubbed environment, streaming output, limits and full-tree kill."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import psutil

_SECRET_ENV = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY|CREDENTIAL|AUTH)", re.I)
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")


def clean_env(keep: Sequence[str] = (), extra: dict[str, str] | None = None) -> dict[str, str]:
    """The current environment without anything that looks like a credential."""
    allowed = {k.upper() for k in keep}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed or not _SECRET_ENV.search(k)}
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "NO_COLOR": "1"})
    env.update(extra or {})
    return env


def strip_ansi(text: str) -> str:
    return _ANSI.sub("", text)


@dataclass(slots=True)
class ProcessResult:
    exit_code: int | None
    output: str
    truncated: bool
    duration_ms: float
    timed_out: bool = False


class _Tail:
    """Keeps the start and the end of long output, which is where errors are."""

    def __init__(self, limit: int) -> None:
        self.head_limit, self.tail_limit = limit // 3, limit - limit // 3
        self.head = ""
        self.tail = ""
        self.dropped = 0

    def add(self, text: str) -> None:
        if len(self.head) < self.head_limit:
            take = self.head_limit - len(self.head)
            self.head, text = self.head + text[:take], text[take:]
        self.tail += text
        if len(self.tail) > self.tail_limit * 2:
            self.dropped += len(self.tail) - self.tail_limit
            self.tail = self.tail[-self.tail_limit :]

    def text(self) -> tuple[str, bool]:
        tail, dropped = self.tail, self.dropped
        if len(tail) > self.tail_limit:
            dropped += len(tail) - self.tail_limit
            tail = tail[-self.tail_limit :]
        if dropped:
            return f"{self.head}\n[... {dropped} characters left out ...]\n{tail}", True
        return self.head + tail, False


def kill_tree(pid: int) -> None:
    try:
        root = psutil.Process(pid)
        victims = [*root.children(recursive=True), root]
    except psutil.NoSuchProcess:
        return
    for proc in victims:
        try:
            proc.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(victims, timeout=3)


class ProcessRunner:
    def __init__(self) -> None:
        self._live: set[int] = set()

    @property
    def live(self) -> list[int]:
        return sorted(self._live)

    def kill_all(self) -> None:
        for pid in tuple(self._live):
            kill_tree(pid)

    async def run(
        self,
        argv: Sequence[str],
        *,
        cwd: str | None = None,
        timeout: float = 120,
        env: dict[str, str] | None = None,
        on_output: Callable[[str], None] | None = None,
        stdin: bytes | None = None,
        limit: int = 60_000,
    ) -> ProcessResult:
        start = time.perf_counter()
        kwargs: dict = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=env if env is not None else clean_env(),
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            **kwargs,
        )
        self._live.add(proc.pid)
        buffer = _Tail(limit)
        timed_out = False

        async def pump() -> None:
            import codecs

            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            assert proc.stdout is not None
            while chunk := await proc.stdout.read(8192):
                text = strip_ansi(decoder.decode(chunk)).replace("\r\n", "\n")
                buffer.add(text)
                if on_output and text:
                    on_output(text)

        try:
            if stdin is not None and proc.stdin is not None:
                proc.stdin.write(stdin)
                await proc.stdin.drain()
                proc.stdin.close()
            try:
                async with asyncio.timeout(timeout):
                    await pump()
                    await proc.wait()
            except TimeoutError:
                timed_out = True
        finally:
            # Reached on success, timeout and cancellation alike: never leave a child behind.
            if proc.returncode is None:
                await asyncio.shield(asyncio.to_thread(kill_tree, proc.pid))
                try:
                    async with asyncio.timeout(3):
                        await proc.wait()
                except TimeoutError:
                    pass
            self._live.discard(proc.pid)
        text, truncated = buffer.text()
        return ProcessResult(proc.returncode, text, truncated, (time.perf_counter() - start) * 1000, timed_out)
