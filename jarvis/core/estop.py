"""Emergency stop. It latches: once pressed, nothing acts until the owner resets it."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from .audit import AuditLog
from .events import EventBus


class EmergencyStop:
    def __init__(self, bus: EventBus, audit: AuditLog) -> None:
        self._bus = bus
        self._audit = audit
        self._flag = threading.Event()
        self._hooks: list[Callable[[], None]] = []
        self.reason = ""
        self.since: float | None = None

    @property
    def active(self) -> bool:
        return self._flag.is_set()

    def on_trigger(self, hook: Callable[[], None]) -> None:
        """Hooks must return quickly and must be safe from any thread."""
        self._hooks.append(hook)

    def trigger(self, reason: str, actor: str = "owner") -> None:
        already = self._flag.is_set()
        self._flag.set()
        errors = []
        for hook in self._hooks:
            try:
                hook()
            except Exception as exc:  # one failing hook must not keep the others from stopping
                errors.append(f"{getattr(hook, '__qualname__', hook)}: {exc}")
        if not already:
            self.reason, self.since = reason, time.time()
            self._audit.log("system", "emergency stop", actor=actor, target=reason, status="stopped", errors=errors)
        self._bus.publish("estop", **self.state())

    def reset(self, actor: str = "owner") -> None:
        if not self._flag.is_set():
            return
        self._flag.clear()
        self.reason, self.since = "", None
        self._audit.log("system", "emergency stop reset", actor=actor)
        self._bus.publish("estop", **self.state())

    def state(self) -> dict[str, Any]:
        return {"active": self.active, "reason": self.reason, "since": self.since}
