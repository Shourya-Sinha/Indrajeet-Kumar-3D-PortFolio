"""Run child processes with a scrubbed environment, streaming output, limits and full-tree kill."""

from __future__ import annotations

import asyncio
import contextlib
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

        pump_task = asyncio.create_task(pump())
        try:
            try:
                async with asyncio.timeout(timeout):
                    if stdin is not None and proc.stdin is not None:
                        proc.stdin.write(stdin)
                        await proc.stdin.drain()
                        proc.stdin.close()
                    # Wait for the child to exit, not for the pipe to close. asyncio's
                    # own wait() returns only when every pipe is done, and a grandchild
                    # can hold one open — the Gradle daemon does on Windows — which
                    # would turn a finished build into a timeout.
                    while proc.returncode is None:  # noqa: ASYNC110 - the watcher sets returncode; there is no Event to await
                        await asyncio.sleep(0.03)
            except TimeoutError:
                timed_out = True
            try:
                async with asyncio.timeout(1):  # read what is already buffered, then stop
                    await pump_task
            except TimeoutError:
                pass
        finally:
            # Reached on success, timeout and cancellation alike: never leave a child behind.
            self._live.discard(proc.pid)
            if not pump_task.done():
                pump_task.cancel()
                with contextlib.suppress(BaseException):
                    await pump_task
            try:
                with contextlib.suppress(Exception):
                    if proc.returncode is None:
                        kill_tree(proc.pid)  # on purpose not in a task: cancelling this one must not skip it
                        async with asyncio.timeout(1):  # give the watcher a moment to record the code
                            while proc.returncode is None:  # noqa: ASYNC110
                                await asyncio.sleep(0.03)
            finally:
                # The transport must not outlive the loop. A second cancellation can
                # interrupt the wait above; the garbage collector would then meet a
                # dead loop and CI would show "Event loop is closed".
                with contextlib.suppress(Exception):
                    if proc._transport is not None and not proc._transport.is_closing():
                        proc._transport.close()
        text, truncated = buffer.text()
        return ProcessResult(proc.returncode, text, truncated, (time.perf_counter() - start) * 1000, timed_out)
