"""Finding and starting programs by the names people use for them."""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from functools import lru_cache
from typing import Any

from ..config.paths import data_file
from .types import DesktopError

_cache: tuple[float, dict[str, str]] = (0.0, {})
_EXECUTABLES = re.compile(r"[\w.+-]{1,60}")


@lru_cache(maxsize=1)
def _known() -> dict[str, list[str]]:
    return json.loads(data_file("apps.json").read_text(encoding="utf-8"))


def aliases(name: str) -> list[str]:
    """What the owner said, then the names Windows may know it by."""
    key = name.strip().lower()
    return list(dict.fromkeys([key, *(_known().get(key) or [])]))


def start_menu() -> dict[str, str]:
    """Start menu name -> app ID. Reading it takes about a second, so it is kept for ten minutes."""
    global _cache
    at, apps = _cache
    if apps and time.monotonic() - at < 600:
        return apps
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
        capture_output=True, encoding="utf-8", errors="replace", timeout=20, check=False, stdin=subprocess.DEVNULL, creationflags=0x08000000 if sys.platform == "win32" else 0,
    )  # fmt: skip
    try:
        rows = json.loads(done.stdout or "[]")
    except ValueError:
        rows = []
    apps = {r["Name"]: r["AppID"] for r in (rows if isinstance(rows, list) else [rows]) if r.get("Name") and r.get("AppID")}
    if apps:
        _cache = (time.monotonic(), apps)
    return apps


def _app_path(name: str) -> str | None:
    """Programs register themselves under App Paths even when they are not on PATH."""
    if sys.platform != "win32" or not _EXECUTABLES.fullmatch(name):
        return None
    import winreg

    exe = name if name.lower().endswith(".exe") else f"{name}.exe"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as key:
                path = winreg.QueryValue(key, None).strip('"')
                if os.path.isfile(path):
                    return path
        except OSError:
            continue
    return None


def locate(name: str, menu: dict[str, str]) -> tuple[str, str]:
    """(display name, what to start). Raises with suggestions when nothing fits."""
    lower = {k.lower(): k for k in menu}
    names = aliases(name)
    for candidate in names:
        if candidate.lower() in lower:
            title = lower[candidate.lower()]
            return title, f"shell:AppsFolder\\{menu[title]}"
    for candidate in names:
        if re.fullmatch(r"ms-[a-z-]+:", candidate):
            return name, candidate
        path = shutil.which(candidate) if _EXECUTABLES.fullmatch(candidate) and candidate != names[0] else None
        if path := path or _app_path(candidate):
            return candidate, path
    starts = [k for low, k in lower.items() if low.startswith(names[0]) or names[0] in low.split()]
    if len(starts) == 1:
        return starts[0], f"shell:AppsFolder\\{menu[starts[0]]}"
    close = starts[:4] or [lower[c] for c in difflib.get_close_matches(names[0], lower, 3, 0.6)]
    hint = f" Did you mean {', '.join(close)}?" if close else " Check the name in the Start menu."
    raise DesktopError(f"No installed program is called '{name}'.{hint}")


async def launch(desktop: Any, name: str) -> tuple[str, str]:
    """Start a program and wait for its window. Returns (display name, window title or empty)."""
    menu = await asyncio.to_thread(start_menu)
    title, target = locate(name, menu)
    before = {w.handle for w in await desktop.run(desktop.windows)}
    await asyncio.to_thread(os.startfile, target)  # type: ignore[attr-defined]
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        await asyncio.sleep(0.3)
        windows = await desktop.run(desktop.windows)
        if fresh := [w for w in windows if w.handle not in before]:
            return title, fresh[0].title
        try:
            shown = await desktop.run(desktop.target, name)
        except DesktopError:
            continue
        if time.monotonic() > deadline - 9:  # it was already open and simply came forward
            return title, shown.title
    return title, ""
