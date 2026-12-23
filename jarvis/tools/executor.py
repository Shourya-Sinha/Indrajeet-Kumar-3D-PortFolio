"""The only path from a request to an action.

validate -> availability -> assess -> policy -> approval -> run with timeout -> record

Agents, voice, workflows and the control panel all come through `execute`. Nothing else calls a
tool handler, so a permission rule holds no matter where the request came from.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from ..core.db import dumps_within, in_every_text, new_id
from ..security.levels import Assessment, Level, PolicyDenied
from ..security.permissions import Requester, digest_of
from ..security.untrusted import warning_signs
from .base import Tool, ToolContext, ToolError, ToolResult

if TYPE_CHECKING:
    from ..runtime import Jarvis

log = logging.getLogger("jarvis.tools")


class LiveOutput:
    """Sends live output line by line, so a secret split over two chunks is still masked."""

    def __init__(self, app: Jarvis, call_id: str, run_id: str | None) -> None:
        self._app, self._call_id, self._run_id, self._rest = app, call_id, run_id, ""
        self._in_key = False  # inside a private key block

    def __call__(self, text: str) -> None:
        lines, _, self._rest = (self._rest + text).rpartition("\n")
        if lines or "\n" in text:
            self._send(lines + "\n")

    def flush(self) -> None:
        if self._rest:
            self._send(self._rest)
            self._rest = ""

    def _send(self, text: str) -> None:
        if self._in_key:
            _, end, text = text.partition("-----END ")
            if not end:
                return
            self._in_key, text = False, text.partition("-----\n")[2]
        start = text.rfind("-----BEGIN ")
        self._in_key = start >= 0 and "PRIVATE KEY" in text[start:].split("\n", 1)[0] and "-----END " not in text[start:]
        self._app.bus.publish("tool.output", call_id=self._call_id, run_id=self._run_id, text=self._app.secrets.redact(text))


class ToolExecutor:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self._active: dict[str, asyncio.Task[ToolResult]] = {}
        app.estop.on_trigger(self._on_estop)

    @property
    def active(self) -> list[str]:
        return list(self._active)

    def _on_estop(self) -> None:
        loop = self._app.loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(self.cancel_all)

    def cancel_all(self) -> None:
        for task in tuple(self._active.values()):
            task.cancel()

    def cancel(self, call_id: str) -> bool:
        """Stops one running call; the run it belongs to goes on."""
        task = self._active.get(call_id)
        return bool(task and task.cancel())

    async def execute(
        self, tool_id: str, args: dict[str, Any] | None, who: Requester, *, scratch: dict[str, Any] | None = None, call_id: str = ""
    ) -> ToolResult:
        app, call_id = self._app, call_id or new_id("call")
        started = time.time()
        tool = app.tools.get(tool_id)
        if tool is None or (tool.owner_only and who.actor != "owner"):
            return self._refuse(call_id, tool_id, who, "failed", f"There is no tool called '{tool_id}'.", started)
        try:
            params = tool.params.model_validate(args or {})
        except ValidationError as exc:
            problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors()[:5])
            return self._refuse(call_id, tool_id, who, "failed", f"The arguments are not valid: {problems}", started, tool)
        if tool.available:
            ok, why = tool.available(app)
            if not ok:
                return self._refuse(call_id, tool_id, who, "unavailable", why, started, tool)

        ctx = ToolContext(app, who, call_id, scratch=scratch if scratch is not None else {})
        ctx.output = live = LiveOutput(app, call_id, who.run_id)
        clean_args = params.model_dump(mode="json")
        digest = digest_of(tool_id, clean_args)
        try:
            assessment = await self._assess(tool, params, ctx)
        except (PolicyDenied, ToolError) as exc:
            return self._refuse(call_id, tool_id, who, "denied" if isinstance(exc, PolicyDenied) else "failed", str(exc), started, tool)

        shown_args = in_every_text(app.secrets.redact, clean_args) if tool.audit == "full" else {k: f"<{type(v).__name__}, {len(str(v))} characters>" for k, v in clean_args.items()}
        record = {
            "id": call_id, "run_id": who.run_id, "tool": tool_id, "actor": who.actor, "level": int(assessment.level), "status": "waiting",
            "summary": app.secrets.redact(assessment.summary), "target": app.secrets.redact(assessment.target), "args": dumps_within(shown_args, 20_000),
            "result": None, "error": None, "approval_id": None, "started_at": started, "duration_ms": None,
        }  # fmt: skip
        app.db.insert("tool_calls", record)
        app.bus.publish("tool.started", **{**record, "args": shown_args, "name": tool.name, "category": tool.category, "source": who.source})

        decision = app.permissions.decide(tool_id, assessment, who, digest)
        if decision.action == "deny":
            return self._finish(tool, call_id, who, assessment, "denied", ToolResult(decision.reason, ok=False), started)
        if decision.action == "ask":
            app.bus.publish("tool.waiting", call_id=call_id, run_id=who.run_id, reason=decision.reason)
            try:
                approved, approval = await app.permissions.request(tool_id, call_id, assessment, who, decision.reason, digest)
            except asyncio.CancelledError:
                self._finish(tool, call_id, who, assessment, "cancelled", ToolResult("Stopped before it ran.", ok=False), started)
                raise
            app.db.update("tool_calls", call_id, approval_id=approval.id)
            if not approved:
                text = {"denied": "You declined this action.", "expired": "The approval request ran out of time."}.get(
                    approval.status, "The action was stopped before it ran."
                )
                return self._finish(tool, call_id, who, assessment, "denied", ToolResult(text, ok=False), started)
            if app.estop.active:
                return self._finish(tool, call_id, who, assessment, "denied", ToolResult("Emergency stop is active.", ok=False), started)
            # The world may have moved while the owner was deciding: check the same action again.
            try:
                again = await self._assess(tool, params, ctx)
            except (PolicyDenied, ToolError) as exc:
                return self._finish(tool, call_id, who, assessment, "denied", ToolResult(str(exc), ok=False), started)
            if again.deny or again.level > assessment.level or again.target != assessment.target:
                text = again.deny or "The target changed after you approved it, so nothing was done. Try again."
                return self._finish(tool, call_id, who, assessment, "denied", ToolResult(text, ok=False), started)

        app.db.update("tool_calls", call_id, status="running")
        app.bus.publish("tool.running", call_id=call_id, run_id=who.run_id)
        began = time.time()
        task = asyncio.ensure_future(tool.handler(params, ctx))
        self._active[call_id] = task
        status = "ok"
        try:
            async with asyncio.timeout(self._timeout(tool, params)):
                result = await task
            if not result.ok:
                status = "failed"
        except TimeoutError:
            status, result = "timeout", ToolResult(f"{tool.name} was stopped after {self._timeout(tool, params):.0f} s without finishing.", ok=False)
        except (PolicyDenied, ToolError) as exc:
            status, result = ("denied" if isinstance(exc, PolicyDenied) else "failed"), ToolResult(str(exc), ok=False)
        except asyncio.CancelledError:
            result = ToolResult("Stopped.", ok=False)
            self._finish(tool, call_id, who, assessment, "cancelled", result, began)
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise  # the whole run is being cancelled
            return result  # only this tool was stopped, for example by the emergency stop
        except Exception as exc:
            log.exception("tool %s failed", tool_id)
            status, result = "failed", ToolResult(f"{tool.name} failed: {type(exc).__name__}: {exc}", ok=False)
        finally:
            self._active.pop(call_id, None)
            live.flush()
        return self._finish(tool, call_id, who, assessment, status, result, began)

    @staticmethod
    def _timeout(tool: Tool, params: Any) -> float:
        # A tool may expose its own timeout argument; allow a little time for its cleanup.
        requested = getattr(params, "timeout_s", None)
        return float(requested) + 10 if requested else tool.timeout_s

    @staticmethod
    async def _assess(tool: Tool, params: Any, ctx: ToolContext) -> Assessment:
        if tool.assess is None:
            return Assessment(tool.level, tool.name)
        verdict = tool.assess(params, ctx)
        return await verdict if inspect.isawaitable(verdict) else verdict

    def _refuse(self, call_id: str, tool_id: str, who: Requester, status: str, message: str, started: float, tool: Tool | None = None) -> ToolResult:
        """A call that never reached the policy step is still recorded."""
        app = self._app
        row = {
            "id": call_id, "run_id": who.run_id, "tool": tool_id, "actor": who.actor, "level": int(tool.level) if tool else 0, "status": "waiting",
            "summary": tool.name if tool else tool_id, "target": "", "args": "{}", "started_at": started,
        }  # fmt: skip
        app.db.insert("tool_calls", row)
        app.bus.publish("tool.started", **{**row, "args": {}, "name": row["summary"], "category": tool.category if tool else "", "source": who.source})
        fake = Assessment(Level(max(1, row["level"])), row["summary"])
        return self._finish(tool, call_id, who, fake, status, ToolResult(message, ok=False), started, tool_id)

    def _finish(
        self, tool: Tool | None, call_id: str, who: Requester, a: Assessment, status: str, result: ToolResult, began: float, tool_id: str = ""
    ) -> ToolResult:
        app = self._app
        duration = (time.time() - began) * 1000
        if not result.content:
            result.content = result.summary
        if result.untrusted and (signs := warning_signs(result.content)):
            result.data["warnings"] = signs
            app.audit.log("security", "outside content looks like an instruction attempt", actor=who.actor, target=result.untrusted, status="warning", run_id=who.run_id, signs=signs)
            app.bus.publish("security.warning", run_id=who.run_id, call_id=call_id, source=result.untrusted, signs=signs)
        summary = app.secrets.redact(result.summary)
        app.db.update(
            "tool_calls", call_id, status=status, summary=app.secrets.redact(a.summary if status == "ok" else f"{a.summary}: {summary}")[:500],
            result=app.secrets.redact(result.content)[:20000] if not (tool and tool.audit == "summary") else summary,
            error=None if result.ok else summary, duration_ms=duration,
        )  # fmt: skip
        name = tool.id if tool else tool_id
        app.audit.log("tool", a.summary, actor=who.actor, target=a.target, status=status, level=int(a.level), run_id=who.run_id, duration_ms=duration, tool=name, source=who.source, outcome=summary[:500])
        if status in ("ok", "failed", "timeout"):
            app.metrics.record("tool.ms", duration, tool=name)
        app.bus.publish("tool.finished", call_id=call_id, run_id=who.run_id, tool=name, status=status, summary=summary, duration_ms=duration, data=result.data)
        return result
