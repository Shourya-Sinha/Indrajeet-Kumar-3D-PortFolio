"""Who may use the control panel: browsers that were paired with a one-time code from this computer.

The code comes from the terminal or from the link JARVIS opens at start. The browser trades it for a session token and
sends that in a header. There are no cookies, so another website cannot make the browser act here.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..runtime import Jarvis

_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # without 0, O, 1 and I
SESSION_DAYS = 30
_EVERYWHERE = ("0.0.0.0", "::")  # noqa: S104 - only compared, never bound here


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class Sessions:
    def __init__(self, app: Jarvis) -> None:
        self._db = app.db
        self._audit = app.audit
        self._codes: dict[str, float] = {}
        self._failures: list[float] = []
        self._ended = asyncio.Event()
        self.control_token = secrets.token_urlsafe(32)  # for the jarvis command on this computer, see runtime.json

    def new_code(self, minutes: float = 10) -> str:
        code = "".join(secrets.choice(_LETTERS) for _ in range(8))
        self._codes[_hash(code)] = time.time() + minutes * 60
        return f"{code[:4]}-{code[4:]}"

    def redeem(self, code: str, label: str = "") -> str | None:
        """A session token for a valid code. Codes work once; guessing is slowed down to a crawl."""
        now = time.time()
        self._failures = [t for t in self._failures if now - t < 300]
        if len(self._failures) >= 10:
            raise PermissionError("Too many wrong codes. Wait five minutes.")
        key = _hash("".join(c for c in code.upper() if c.isalnum()))
        expires = self._codes.pop(key, 0)
        self._codes = {k: t for k, t in self._codes.items() if t > now}
        if expires < now:
            self._failures.append(now)
            self._audit.log("security", "wrong pairing code", status="blocked")
            return None
        token = secrets.token_urlsafe(32)
        self._db.insert("sessions", {"token_hash": _hash(token), "label": label[:120], "created_at": now, "last_seen": now, "expires_at": now + SESSION_DAYS * 86400})
        self._audit.log("security", "a browser was paired", actor="owner", target=label[:120])
        return token

    def check(self, token: str) -> dict[str, Any] | None:
        if not token:
            return None
        row = self._db.one("SELECT * FROM sessions WHERE token_hash=?", (_hash(token),))
        now = time.time()
        if row is None or row["expires_at"] < now:
            return None
        if now - row["last_seen"] > 300:
            self._db.execute("UPDATE sessions SET last_seen=?, expires_at=? WHERE token_hash=?", (now, now + SESSION_DAYS * 86400, row["token_hash"]))
        return row

    def is_control(self, token: str) -> bool:
        return secrets.compare_digest(token.encode(), self.control_token.encode())

    async def until_ended(self, token: str) -> None:
        """Returns when this browser is no longer paired, so that its open connection ends as well."""
        while self.check(token) is not None:
            try:
                async with asyncio.timeout(600):
                    await self._ended.wait()
            except TimeoutError:
                continue

    def _signal(self) -> None:
        self._ended.set()
        self._ended = asyncio.Event()

    def end(self, token: str) -> None:
        self._db.execute("DELETE FROM sessions WHERE token_hash=?", (_hash(token),))
        self._signal()

    def end_others(self, token: str) -> int:
        count = self._db.execute("DELETE FROM sessions WHERE token_hash!=?", (_hash(token),))
        self._signal()
        self._audit.log("security", "other browsers signed out", actor="owner", count=count)
        return count

    def list(self, token: str) -> list[dict[str, Any]]:
        rows = self._db.query("SELECT token_hash, label, created_at, last_seen FROM sessions WHERE expires_at>? ORDER BY last_seen DESC", (time.time(),))
        return [{"label": r["label"], "created_at": r["created_at"], "last_seen": r["last_seen"], "this": r["token_hash"] == _hash(token)} for r in rows]


def write_runtime_file(app: Jarvis, sessions: Sessions, host: str, port: int) -> None:
    """Lets `jarvis link`, `jarvis ask` and `jarvis stop` find the running instance. Only this user can read it."""
    path = app.paths.runtime_file
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"host": "127.0.0.1" if host in _EVERYWHERE else host, "port": port, "pid": os.getpid(), "token": sessions.control_token, "started_at": time.time()}, fh)
