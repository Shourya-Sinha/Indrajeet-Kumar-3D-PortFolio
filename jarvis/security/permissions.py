"""The single place that decides whether a tool call may run, and the queue of owner approvals."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from ..config.settings import Settings
from ..core.audit import AuditLog
from ..core.db import Database, dumps_within, in_every_text, new_id
from ..core.estop import EmergencyStop
from ..core.events import EventBus
from .levels import EGRESS, EXEC, INPUT, LEVEL_NAMES, WRITE, Assessment, Level
from .untrusted import reveal

Action = Literal["allow", "ask", "deny"]


@dataclass(slots=True)
class Decision:
    action: Action
    reason: str


@dataclass(slots=True)
class Requester:
    """Who is asking. Built by the server from the session and the run, never from model output."""

    actor: str  # "owner" only for a control the owner pressed in the authenticated UI
    source: str = "text"  # text, voice, automation, ui
    run_id: str | None = None
    tainted: bool = False
    known_origins: frozenset[str] = frozenset()
    preapproved: frozenset[str] = frozenset()

    @property
    def direct(self) -> bool:
        return self.actor == "owner" and self.source == "ui"


@dataclass(slots=True)
class Grant:
    tool: str
    key: str
    run_id: str | None
    expires_at: float


@dataclass(slots=True)
class Approval:
    id: str
    run_id: str | None
    call_id: str
    tool: str
    level: Level
    summary: str
    target: str
    reason: str
    detail: dict[str, Any]
    digest: str
    grant_key: str
    confirm_phrase: str
    source: str
    requested_at: float
    expires_at: float
    status: str = "pending"
    scope: str = ""
    decided_at: float | None = None
    future: asyncio.Future[bool] | None = field(default=None, repr=False)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "run_id": self.run_id, "call_id": self.call_id, "tool": self.tool, "level": int(self.level),
            "level_name": LEVEL_NAMES[self.level], "summary": self.summary, "target": self.target, "reason": self.reason,
            "detail": self.detail, "digest": self.digest, "can_grant": bool(self.grant_key) and self.level < Level.CRITICAL,
            "covers": covers(self.grant_key) if self.grant_key else "",
            "confirm_phrase": self.confirm_phrase, "source": self.source, "requested_at": self.requested_at,
            "expires_at": self.expires_at, "status": self.status, "scope": self.scope, "decided_at": self.decided_at,
        }  # fmt: skip


_COVERS = {
    "cmd": "running exactly this again: {}", "write": "changing files in {}", "app": "opening {}", "open": "opening {}", "web": "opening {}", "window": "{} for any window", "click": "clicking in {}", "media": "the media keys",
    "apply": "applying prepared changes in {}", "test": "running the tests in {}", "build": "building in {}", "lint": "checking the style in {}",
    "mouse": "the mouse in {}", "type": "typing into {}", "keys": "pressing keys in {}", "browser": "using {} in the browser", "play": "playing on {}", "clipboard": "the clipboard",
    "search": "searching the web", "scroll": "scrolling", "workflow": "running this workflow", "finding": "judging findings", "share": "sending private data to {}",
}  # fmt: skip


def covers(key: str) -> str:
    """What a permission that lasts covers, in words for the owner."""
    base, _, special = key.partition("|")
    kind, _, what = base.partition(":")
    return (_COVERS.get(kind, "{}").format(what) or key) + (f" ({special})" if special else "")


def digest_of(tool: str, args: dict[str, Any]) -> str:
    import json

    return hashlib.sha256(f"{tool}\n{json.dumps(args, sort_keys=True, default=str)}".encode()).hexdigest()


class PermissionEngine:
    def __init__(self, settings: Callable[[], Settings], db: Database, bus: EventBus, audit: AuditLog, estop: EmergencyStop, redact: Callable[[str], str]) -> None:
        self._settings = settings
        self._redact = redact
        self._db = db
        self._bus = bus
        self._audit = audit
        self._estop = estop
        self._grants: list[Grant] = []
        self._pending: dict[str, Approval] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        estop.on_trigger(self._on_estop)

    # -- deciding -----------------------------------------------------------------------------

    def decide(self, tool: str, a: Assessment, who: Requester, digest: str) -> Decision:
        policy = self._settings().permissions
        if self._estop.active and a.level > Level.READ:
            return Decision("deny", "Emergency stop is active. Reset it to continue.")
        if a.deny:
            return Decision("deny", a.deny)
        if policy.lockdown and a.level > Level.READ:
            return Decision("deny", "Lockdown is on, so JARVIS can only read.")

        by_level: dict[Level, str] = {
            Level.READ: policy.read_only,
            Level.NORMAL: policy.normal,
            Level.ELEVATED: policy.elevated,
            Level.CRITICAL: policy.critical,
        }
        action: str = by_level[a.level]
        reason = f"your rule for {LEVEL_NAMES[a.level].lower()} actions is '{action}'"
        override = policy.overrides.get(tool)
        if override and not (override == "allow" and a.level is Level.CRITICAL):
            action, reason = override, f"your setting for this tool is '{override}'"
        if action == "deny":
            return Decision("deny", f"Blocked: {reason}.")

        # A press on a control is the owner's own act. Critical ones still need the typed confirmation.
        if who.direct:
            return Decision("ask", "critical actions are always confirmed") if a.level is Level.CRITICAL else Decision("allow", "you pressed this control")

        if action == "allow":
            why = a.ask or self._untrusted_reason(a, who, policy.untrusted_escalation)
            if why:
                action, reason = "ask", why
        if action == "ask" and a.ask:
            reason = a.ask  # says more than the name of the rule
        if action == "ask" and a.level < Level.CRITICAL:
            if digest in who.preapproved:
                return Decision("allow", "you approved this exact step when saving the workflow")
            if grant := self._find_grant(tool, a.key, who.run_id):
                left = max(0, int((grant.expires_at - time.time()) / 60))
                return Decision("allow", f"you already allowed this ({left} min left)")
        return Decision(action, reason)  # type: ignore[arg-type]

    @staticmethod
    def _untrusted_reason(a: Assessment, who: Requester, mode: str) -> str:
        """After reading outside content, a model may be following someone else's orders."""
        if mode == "off" or not who.tainted or (a.level is Level.READ and EGRESS not in a.effects):
            return ""
        if mode == "strict" and a.level > Level.READ:
            return "this task has read outside content"
        if EGRESS in a.effects and a.origin not in who.known_origins:
            return f"this task has read outside content and now wants to contact {a.origin or 'a new address'}"
        if a.effects & {INPUT, EXEC}:
            return "this task has read outside content and now wants to act on the computer"
        if WRITE in a.effects:
            return "this task has read outside content and now wants to change something"
        return ""

    # -- grants -------------------------------------------------------------------------------

    def _find_grant(self, tool: str, key: str, run_id: str | None) -> Grant | None:
        if not key:
            return None
        cutoff = time.time()
        self._grants = [g for g in self._grants if g.expires_at > cutoff]
        return next((g for g in self._grants if g.tool == tool and g.key == key and g.run_id in (None, run_id)), None)

    def has_grant(self, tool: str, key: str, run_id: str | None) -> bool:
        return self._find_grant(tool, key, run_id) is not None

    def grants(self) -> list[dict[str, Any]]:
        cutoff = time.time()
        return [{"tool": g.tool, "key": g.key, "covers": covers(g.key), "run_id": g.run_id, "expires_at": g.expires_at} for g in self._grants if g.expires_at > cutoff]

    def revoke_all(self, actor: str = "owner") -> int:
        count = len(self.grants())
        self._grants.clear()
        denied = self.cancel_pending(reason="revoked")
        self._audit.log("permission", "all permissions revoked", actor=actor, grants=count, pending=denied)
        self._bus.publish("grants", grants=[])
        return count

    # -- approvals ----------------------------------------------------------------------------

    def pending(self) -> list[dict[str, Any]]:
        return [a.as_dict() for a in self._pending.values()]

    async def request(self, tool: str, call_id: str, a: Assessment, who: Requester, reason: str, digest: str) -> tuple[bool, Approval]:
        """Ask the owner and wait. Only `resolve`, reached through the authenticated API, can say yes."""
        self._loop = asyncio.get_running_loop()
        at = time.time()
        approval = Approval(
            # Characters that reverse or hide text would let a command look like a different one on the card.
            id=new_id("apr"), run_id=who.run_id, call_id=call_id, tool=tool, level=a.level, summary=reveal(a.summary), target=reveal(a.target),
            reason=reason, detail=in_every_text(reveal, a.detail), digest=digest, grant_key=a.key if a.level < Level.CRITICAL else "",
            confirm_phrase=(a.confirm_phrase or "confirm") if a.level is Level.CRITICAL else "", source=who.source,
            requested_at=at, expires_at=at + self._settings().permissions.approval_timeout_s, future=self._loop.create_future(),
        )  # fmt: skip
        self._pending[approval.id] = approval
        self._db.insert(
            "approvals",
            {
                # The card shows the exact action. What stays in the records has its credentials masked.
                "id": approval.id, "run_id": approval.run_id, "call_id": call_id, "tool": tool, "level": int(a.level), "summary": self._redact(a.summary),
                "target": self._redact(a.target), "reason": reason, "detail": dumps_within(in_every_text(self._redact, a.detail), 20_000), "digest": digest, "status": "pending",
                "scope": "", "requested_at": at, "decided_at": None,
            },
        )  # fmt: skip
        self._audit.log("permission", f"approval requested: {a.summary}", actor=who.actor, target=a.target, status="pending", level=int(a.level), run_id=who.run_id, tool=tool, reason=reason)
        self._bus.publish("approval.requested", **approval.as_dict())
        try:
            async with asyncio.timeout(approval.expires_at - at):
                assert approval.future is not None
                approved = await approval.future
        except TimeoutError:
            approved = False
            self._finish(approval, "expired")
        except asyncio.CancelledError:
            self._finish(approval, "cancelled")
            raise
        return approved, approval

    def resolve(self, approval_id: str, approve: bool, scope: str = "once", confirm: str = "") -> dict[str, Any]:
        approval = self._pending.get(approval_id)
        if approval is None:
            raise KeyError("this request is no longer waiting for an answer")
        if approve and self._estop.active:
            raise PermissionError("Emergency stop is active. Reset it first.")
        if approve and approval.confirm_phrase and confirm.strip().casefold() != approval.confirm_phrase.casefold():
            raise PermissionError(f'Type "{approval.confirm_phrase}" to confirm this action.')
        if approve and scope in ("run", "session") and approval.grant_key:
            grant = Grant(approval.tool, approval.grant_key, approval.run_id if scope == "run" else None, time.time() + self._settings().permissions.grant_minutes * 60)
            self._grants.append(grant)
            self._bus.publish("grants", grants=self.grants())
        else:
            scope = "once"
        self._finish(approval, "approved" if approve else "denied", scope if approve else "")
        assert approval.future is not None
        if not approval.future.done():
            approval.future.set_result(approve)
        return approval.as_dict()

    def _finish(self, approval: Approval, status: str, scope: str = "") -> None:
        if self._pending.pop(approval.id, None) is None:
            return
        approval.status, approval.scope, approval.decided_at = status, scope, time.time()
        self._db.update("approvals", approval.id, status=status, scope=scope, decided_at=approval.decided_at)
        self._audit.log(
            "permission", f"{status}: {approval.summary}", actor="owner" if status in ("approved", "denied") else "system",
            target=approval.target, status=status, level=int(approval.level), run_id=approval.run_id,
            duration_ms=(approval.decided_at - approval.requested_at) * 1000, tool=approval.tool, scope=scope,
        )  # fmt: skip
        self._bus.publish("approval.resolved", **approval.as_dict())

    def cancel_pending(self, run_id: str | None = None, reason: str = "cancelled") -> int:
        victims = [a for a in self._pending.values() if run_id is None or a.run_id == run_id]
        for approval in victims:
            self._finish(approval, reason)
            if approval.future and not approval.future.done():
                approval.future.set_result(False)
        return len(victims)

    def _on_estop(self) -> None:
        self._grants.clear()
        loop = self._loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(self.cancel_pending, None, "stopped")
        else:
            self.cancel_pending(None, "stopped")
