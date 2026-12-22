"""Finds the project's own lines in a stack trace."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

_FRAMES = [
    re.compile(r'File "(?P<file>[^"\n]+)", line (?P<line>\d+)(?:, in (?P<name>\S+))?'),  # Python
    re.compile(r"^\s*at (?:(?P<name>[\w.$<>\[\] ]+?) )?\(?(?:file://)?(?P<file>(?:[A-Za-z]:)?[^():\n]+):(?P<line>\d+):\d+\)?", re.M),  # JavaScript
    re.compile(r"^\s*at (?P<name>[\w.$<>]+)\((?P<file>[\w$]+\.(?:java|kt|groovy|scala)):(?P<line>\d+)\)", re.M),  # JVM
    re.compile(r"^\s*at (?P<name>[^\n]+?) in (?P<file>[^\n]+?):line (?P<line>\d+)", re.M),  # .NET
    re.compile(r"^\s*(?P<file>\S+\.go):(?P<line>\d+)(?: \+0x[0-9a-f]+)?", re.M),  # Go
    re.compile(r"^#\d+\s+(?P<name>\S.*?)\s+\((?:package:)?(?P<file>[^():]+):(?P<line>\d+)(?::\d+)?\)", re.M),  # Dart
    re.compile(r"^\s*(?:-->|at)\s+(?P<file>\S+\.rs):(?P<line>\d+):\d+", re.M),  # Rust
    re.compile(r"(?P<file>[\w./\\-]+\.(?:c|cc|cpp|cxx|h|hpp|php|rb|dart|ts|tsx|js)):(?P<line>\d+)"),  # compilers and the rest
]


def frames(text: str) -> list[dict[str, Any]]:
    """In the order they appear, without repeats."""
    found: dict[tuple[str, int], tuple[int, str]] = {}
    for pattern in _FRAMES:
        for m in pattern.finditer(text):
            groups = m.groupdict()
            found.setdefault((groups["file"].strip(), int(groups["line"])), (m.start(), (groups.get("name") or "").strip()))
    return [{"file": file, "line": line, "name": name} for (file, line), (_, name) in sorted(found.items(), key=lambda kv: kv[1][0])]


def error_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    named = [line for line in lines if re.match(r"^(?:Uncaught |Caused by: |Exception in thread \"[^\"]+\" )?(?:[\w.$]+(?:Error|Exception|Panic|Warning)\b|panic:|error(?:\[\w+\])?:)", line)]
    return (named[-1] if named else lines[-1] if lines else "")[:500]


def locate(text: str, find: Callable[[str], str | None]) -> list[dict[str, Any]]:
    """`find` turns a file from the trace into a path inside the project, or None for library code."""
    out: list[dict[str, Any]] = []
    for frame in frames(text):
        if (path := find(frame["file"])) and not any(o["path"] == path and o["line"] == frame["line"] for o in out):
            out.append({**frame, "path": path})
    return out[:15]
