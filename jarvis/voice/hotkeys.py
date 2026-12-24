"""System-wide keys: stop everything, and talk. They work whichever program is in front."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

log = logging.getLogger("jarvis.hotkeys")
MODIFIERS = {"alt": 1, "ctrl": 2, "shift": 4, "win": 8}


def parse(combo: str) -> tuple[int, int] | None:
    """'ctrl+alt+x' -> (modifier bits, key code)."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if len(parts) < 2:
        return None
    bits = 0
    for name in parts[:-1]:
        if name not in MODIFIERS:
            return None
        bits |= MODIFIERS[name]
    key = parts[-1]
    if len(key) == 1 and key.isalnum():
        return bits, ord(key.upper())
    if key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return bits, 0x6F + int(key[1:])
    return {"space": (bits, 0x20), "pause": (bits, 0x13), "escape": (bits, 0x1B)}.get(key)


class Hotkeys:
    """`actions` maps a name to (combination, on press, on release or None). Callbacks run on this thread."""

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._id = 0
        self.problems: dict[str, str] = {}
        self.active: dict[str, str] = {}

    def start(self, actions: dict[str, tuple[str, Callable[[], None], Callable[[], None] | None]]) -> None:
        self.stop()
        self.problems, self.active = {}, {}
        if sys.platform != "win32":
            self.problems = dict.fromkeys(actions, "Global keys work on Windows only.")
            return
        ready = threading.Event()
        self._thread = threading.Thread(target=self._loop, args=(actions, ready), name="hotkeys", daemon=True)
        self._thread.start()
        ready.wait(3)

    def _loop(self, actions: dict[str, Any], ready: threading.Event) -> None:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._id = ctypes.windll.kernel32.GetCurrentThreadId()
        names = {}
        for index, (name, (combo, press, release)) in enumerate(actions.items(), 1):
            code = parse(combo)
            if code is None:
                self.problems[name] = f"'{combo}' is not a usable key combination."
            elif not user32.RegisterHotKey(None, index, code[0] | 0x4000, code[1]):  # 0x4000: no repeats while held
                self.problems[name] = f"{combo} is already used by another program. Choose another one in Settings."
            else:
                names[index] = (press, release, code[1])
                self.active[name] = combo
        ready.set()
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message != 0x0312 or message.wParam not in names:
                continue
            press, release, key = names[message.wParam]
            try:
                press()
                if release:  # on its own thread, so the stop key works while the talk key is held
                    threading.Thread(target=self._when_released, args=(user32, key, release), daemon=True).start()
            except Exception:
                log.exception("hotkey failed")
        for index in names:
            user32.UnregisterHotKey(None, index)

    @staticmethod
    def _when_released(user32: Any, key: int, release: Callable[[], None]) -> None:
        while user32.GetAsyncKeyState(key) & 0x8000:
            time.sleep(0.02)
        release()

    def stop(self) -> None:
        if self._thread and self._thread.is_alive():
            ctypes.windll.user32.PostThreadMessageW(self._id, 0x0012, 0, 0)  # WM_QUIT
            self._thread.join(2)
        self._thread = None
