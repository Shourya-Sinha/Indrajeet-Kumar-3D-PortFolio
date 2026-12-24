"""Workflows and reminders: saved steps that run on request, at a time, or when a file arrives.

A workflow has no rights of its own. Every step takes the same way as any other action. The owner may approve single
steps in advance when saving; that covers exactly this tool with exactly these arguments and this target, nothing else.
"""

from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from ..core.db import dumps, new_id
from ..security.levels import Assessment, Level, PolicyDenied
from ..security.permissions import Requester, digest_of
from ..tools.base import ToolContext, ToolError
from .when import describe, next_time

if TYPE_CHECKING:
    from ..runtime import Jarvis

log = logging.getLogger("jarvis.automation")
MAX_STEPS = 30
LATE = 6 * 3600  # a run missed while the computer slept is made up for within this time
_FILE_EVERY = 8.0
_BLANKS = re.compile(r"\{(file|name|date|time)\}")


class Automation:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self._db = app.db
        self.running: dict[str, asyncio.Task] = {}  # run id -> task
        self._of: dict[str, str] = {}  # run id -> workflow id
        self._seen: dict[str, dict[str, tuple[int, float]]] = {}  # workflow -> file -> (size, changed)
        self._wake = asyncio.Event()
        self._last_look = 0.0
        app.estop.on_trigger(self._on_estop)

    # -- reading ------------------------------------------------------------------------------
    def _present(self, row: dict[str, Any]) -> dict[str, Any]:
        trigger = json.loads(row["trigger"])
        steps = json.loads(row["steps"])
        approved = json.loads(row["preapproved"] or "[]")
        return {**row, "steps": steps, "trigger": trigger, "preapproved": [a["step"] for a in approved], "enabled": bool(row["enabled"]), "when": describe(trigger), "reminder": row["description"] == "reminder", "running": row["id"] in self._of.values()}

    def list(self) -> list[dict[str, Any]]:
        return [self._present(r) for r in self._db.query("SELECT * FROM workflows ORDER BY enabled DESC, name COLLATE NOCASE")]

    def get(self, workflow_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM workflows WHERE id=?", (workflow_id,))
        if row is None:
            raise ToolError("There is no such workflow.")
        return self._present(row)

    def find(self, name: str) -> dict[str, Any]:
        low = name.strip().strip("\"'").lower()
        rows = self.list()
        for match in (lambda w: w["id"] == name.strip(), lambda w: w["name"].lower() == low, lambda w: low in w["name"].lower()):
            hits = [w for w in rows if match(w)]
            if len(hits) == 1:
                return hits[0]
            if hits:
                raise ToolError(f"'{name}' fits several: {', '.join(w['name'] for w in hits[:8])}.")
        raise ToolError(f"There is no workflow called '{name}'." + (f" Saved ones: {', '.join(w['name'] for w in rows[:12])}." if rows else ""))

    def match(self, text: str) -> str:
        """The workflow whose spoken phrase or name is the whole request, as in 'work mode' or 'run the backup workflow'."""
        low = re.sub(r"[?!।.,]+$", "", " ".join(text.lower().split()))
        low = re.sub(r"^(?:(?:hey|ok|hi)\s+)?jarvis[\s,]+", "", low)
        named = re.fullmatch(r"(?:run|start|launch|do)\s+(?:the |my )?(.+?)(?:\s+(?:workflow|routine|mode))?|(.+?)\s+(?:workflow |routine |mode )?(?:chalao|chala do|shuru karo|चलाओ|शुरू करो)", low)
        for row in self._db.query("SELECT id, name, trigger FROM workflows WHERE enabled=1 AND description!='reminder'"):
            phrase = json.loads(row["trigger"]).get("phrase", "").lower().strip()
            name = row["name"].lower()
            if low in (phrase, f"{name} workflow", f"{name} routine") and low:
                return row["id"]
            bare = re.sub(r"\s+(?:workflow|routine|mode)$", "", name)
            if named and (named[1] or named[2]) in (name, bare):
                return row["id"]
        return ""

    def runs(self, workflow_id: str = "", limit: int = 50) -> list[dict[str, Any]]:
        where, params = ("WHERE workflow_id=?", (workflow_id,)) if workflow_id else ("", ())
        rows = self._db.query(f"SELECT r.*, w.name FROM workflow_runs r LEFT JOIN workflows w ON w.id=r.workflow_id {where} ORDER BY r.started_at DESC LIMIT ?", (*params, limit))
        return [{**r, "log": json.loads(r["log"] or "[]")} for r in rows]

    # -- saving -------------------------------------------------------------------------------
    async def check(self, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Every step with what it means right now. Raises when a step can never work."""
        if not steps:
            raise ToolError("A workflow needs at least one step.")
        if len(steps) > MAX_STEPS:
            raise ToolError(f"A workflow can have at most {MAX_STEPS} steps.")
        out = []
        for number, step in enumerate(steps, 1):
            if step.get("ask"):
                out.append({"step": number, "text": f"Ask JARVIS: {step['ask']}", "level": 0, "approvable": False, "digest": "", "target": ""})
                continue
            if step.get("wait_s"):
                out.append({"step": number, "text": f"Wait {step['wait_s']:g} s", "level": 0, "approvable": False, "digest": "", "target": ""})
                continue
            tool = self._app.tools.get(step.get("tool", ""))
            if tool is None or tool.owner_only or tool.id.startswith(("workflow_", "delegate")):
                raise ToolError(f"Step {number}: '{step.get('tool')}' cannot be used in a workflow.")
            fills = bool(_BLANKS.search(dumps(step.get("args") or {})))
            try:
                params = tool.params.model_validate(step.get("args") or {})
            except ValidationError as exc:
                raise ToolError(f"Step {number} ({tool.id}): " + "; ".join(f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors()[:3])) from exc
            entry = {"step": number, "text": tool.name, "level": int(tool.level), "approvable": False, "digest": "", "target": "", "asks": False}
            if not fills:
                try:
                    a = await self._assess(tool, params)
                    if a.deny:
                        raise PolicyDenied(a.deny)
                    policy = self._app.permissions.decide(tool.id, a, Requester("automation", "automation"), "")
                    if policy.action == "deny":
                        raise PolicyDenied(policy.reason)
                    entry.update(text=a.summary, level=int(a.level), target=a.target, digest=digest_of(tool.id, params.model_dump(mode="json")), asks=policy.action == "ask", approvable=policy.action == "ask" and a.level < Level.CRITICAL and tool.repeatable)
                except PolicyDenied as exc:
                    raise ToolError(f"Step {number} ({tool.name}): {exc}") from exc
                except ToolError as exc:
                    entry["note"] = f"cannot be checked now: {exc}"  # for example a project that is not open yet
            out.append(entry)
        return out

    async def _assess(self, tool: Any, params: Any) -> Assessment:
        return await self._app.executor._assess(tool, params, ToolContext(self._app, Requester("automation", "automation"), "check"))

    async def save(self, name: str, steps: list[dict[str, Any]], trigger: dict[str, Any], *, workflow_id: str = "", approve: bool | None = False, enabled: bool = True, description: str = "") -> dict[str, Any]:
        """`approve` lets the listed steps run without asking again. Only call it after the owner agreed to them.
        None keeps what was approved before, as far as those steps still mean the same."""
        name = " ".join(name.split())[:80]
        if not name:
            raise ToolError("The workflow needs a name.")
        twin = self._db.one("SELECT id FROM workflows WHERE name=? COLLATE NOCASE AND id!=? AND description!='reminder'", (name, workflow_id))
        if twin and description != "reminder":
            raise ToolError(f"There is already a workflow called '{name}'.")
        self._check_trigger(trigger)
        meaning = await self.check(steps)
        before = json.loads(self._db.scalar("SELECT preapproved FROM workflows WHERE id=?", (workflow_id,)) or "[]") if approve is None else []
        kept = {(a["digest"], a["target"]) for a in before}
        now = time.time()
        following = next_time(trigger, datetime.now())
        if trigger["kind"] == "once" and following is None:
            raise ToolError("That time is already over.")
        row = {
            "name": name, "description": description[:500], "steps": dumps(steps), "trigger": dumps(trigger), "enabled": int(enabled), "updated_at": now, "next_run_at": following.timestamp() if following and enabled else None,
            "preapproved": dumps([{"step": m["step"], "digest": m["digest"], "target": m["target"]} for m in meaning if m["approvable"] and (approve or (m["digest"], m["target"]) in kept)]),
        }  # fmt: skip
        if workflow_id:
            self.get(workflow_id)
            self._db.update("workflows", workflow_id, **row)
        else:
            workflow_id = new_id("wfl")
            self._db.insert("workflows", {"id": workflow_id, "created_at": now, **row})
        self._seen.pop(workflow_id, None)
        self._changed(workflow_id)
        return self.get(workflow_id)

    def _check_trigger(self, trigger: dict[str, Any]) -> None:
        kind = trigger.get("kind")
        if kind not in ("manual", "once", "daily", "interval", "file", "start"):
            raise ToolError("The workflow needs a start: on request, at a time, repeatedly, when JARVIS starts, or when a file arrives.")
        try:
            if kind in ("once", "daily", "interval"):
                next_time(trigger, datetime.now())
        except (KeyError, ValueError, TypeError) as exc:
            raise ToolError(f"The time is not usable: {exc}") from exc
        if kind == "interval" and int(trigger["minutes"]) < 1:
            raise ToolError("The shortest interval is one minute.")
        if kind == "file":
            folder = self._app.path_policy.check(str(trigger.get("folder") or ""))
            if not folder.is_dir():
                raise ToolError(f"{folder} is not a folder.")
            trigger["folder"] = str(folder)

    def _changed(self, workflow_id: str) -> None:
        self._app.bus.publish("workflow.changed", id=workflow_id)
        self._wake.set()

    def enable(self, workflow_id: str, on: bool) -> dict[str, Any]:
        row = self.get(workflow_id)
        following = next_time(row["trigger"], datetime.now()) if on else None
        if on and row["trigger"]["kind"] == "once" and following is None:
            raise ToolError("The time of this one is over. Give it a new time.")
        self._db.update("workflows", workflow_id, enabled=int(on), next_run_at=following.timestamp() if following else None, updated_at=time.time())
        self._seen.pop(workflow_id, None)
        self._changed(workflow_id)
        return self.get(workflow_id)

    def delete(self, workflow_id: str) -> None:
        self.get(workflow_id)
        for run_id, owner in list(self._of.items()):
            if owner == workflow_id:
                self.cancel(run_id)
        self._db.execute("DELETE FROM workflows WHERE id=?", (workflow_id,))
        self._changed(workflow_id)

    # -- running ------------------------------------------------------------------------------
    def start(self, workflow_id: str, trigger: str = "owner", file: str = "") -> tuple[str, asyncio.Task]:
        """Runs in the background. The task's result is the finished run."""
        workflow = self.get(workflow_id)
        if self._app.estop.active:
            raise ToolError("Emergency stop is active. Reset it to continue.")
        if workflow_id in self._of.values():
            raise ToolError(f"'{workflow['name']}' is already running.")
        run_id = new_id("wfr")
        self._db.insert("workflow_runs", {"id": run_id, "workflow_id": workflow_id, "trigger": trigger, "status": "running", "log": "[]", "started_at": time.time()})
        self._db.update("workflows", workflow_id, last_run_at=time.time())
        self._of[run_id] = workflow_id
        task = self.running[run_id] = self._app.spawn(self._run(run_id, workflow, file), f"workflow {workflow['name']}")

        def done(finished: asyncio.Task) -> None:
            self.running.pop(run_id, None)
            self._of.pop(run_id, None)
            if finished.cancelled() and self._db.scalar("SELECT status FROM workflow_runs WHERE id=?", (run_id,)) == "running":
                self._end(run_id, workflow, "cancelled", [])  # stopped before its first step

        task.add_done_callback(done)
        self._app.bus.publish("workflow.started", run_id=run_id, id=workflow_id, name=workflow["name"], trigger=trigger, steps=len(workflow["steps"]))
        return run_id, task

    async def _run(self, run_id: str, workflow: dict[str, Any], file: str) -> dict[str, Any]:
        approved = {a["step"]: a for a in json.loads(self._db.scalar("SELECT preapproved FROM workflows WHERE id=?", (workflow["id"],)) or "[]")}
        who = Requester(f"automation:{workflow['name']}", "automation", run_id)
        scratch: dict[str, Any] = {}
        notes: list[dict[str, Any]] = []
        status, now = "done", datetime.now()
        blanks = {"file": file, "name": Path(file).name if file else "", "date": f"{now:%Y-%m-%d}", "time": f"{now:%H:%M}"}
        try:
            for number, step in enumerate(workflow["steps"], 1):
                began = time.time()
                self._app.bus.publish("workflow.step", run_id=run_id, id=workflow["id"], step=number, status="running", text=step.get("label") or step.get("tool") or step.get("ask") or "wait")
                ok, text = await self._step(step, blanks, approved.get(number), who, scratch)
                notes.append({"step": number, "what": step.get("tool") or ("ask" if step.get("ask") else "wait"), "ok": ok, "text": self._app.secrets.redact(text)[:2000], "ms": round((time.time() - began) * 1000)})
                self._db.update("workflow_runs", run_id, log=dumps(notes))
                self._app.bus.publish("workflow.step", run_id=run_id, id=workflow["id"], step=number, status="ok" if ok else "failed", text=text[:300])
                if not ok:
                    status = "failed"
                    if not step.get("keep_going"):
                        break
        except asyncio.CancelledError:
            self._end(run_id, workflow, "cancelled", notes)
            raise
        except Exception as exc:
            log.exception("workflow %s failed", workflow["name"])
            notes.append({"step": len(notes) + 1, "what": "", "ok": False, "text": f"{type(exc).__name__}: {exc}", "ms": 0})
            status = "failed"
        return self._end(run_id, workflow, status, notes)

    async def _step(self, step: dict[str, Any], blanks: dict[str, str], approval: dict[str, Any] | None, who: Requester, scratch: dict[str, Any]) -> tuple[bool, str]:
        if step.get("wait_s"):
            await asyncio.sleep(min(float(step["wait_s"]), 3600))
            return True, f"Waited {step['wait_s']:g} s"
        if step.get("ask"):
            # A website can choose the name of a download, so a name filled in is outside content, not the owner's words.
            return await self._ask(_fill(step["ask"], blanks), outside=bool(re.search(r"\{(?:file|name)\}", step["ask"])))
        args = _fill(step.get("args") or {}, blanks)
        who.preapproved = frozenset()
        tool = self._app.tools.get(step["tool"])
        if approval and tool:
            try:
                params = tool.params.model_validate(args)
                meaning = await self._assess(tool, params)
                # The approval counts only while the step still means the same.
                if digest_of(tool.id, params.model_dump(mode="json")) == approval["digest"] and meaning.target == approval["target"]:
                    who.preapproved = frozenset({approval["digest"]})
            except (ValidationError, ToolError, PolicyDenied):
                pass  # the executor explains what is wrong
        result = await self._app.executor.execute(step["tool"], args, who, scratch=scratch)
        return result.ok, result.summary

    async def _ask(self, text: str, *, outside: bool = False) -> tuple[bool, str]:
        """A step in words goes to the agents like any request, and waits for its answer."""
        events = self._app.bus.subscribe("run.finished")
        run = self._app.orchestrator.submit(text, source="automation")
        run.who.tainted = outside
        try:
            async for event in events:
                if event.data["run_id"] == run.id:
                    return event.data["status"] == "done", event.data["text"]
        except asyncio.CancelledError:
            self._app.orchestrator.cancel(run.id)
            raise
        finally:
            events.close()
        return False, "Stopped."

    def _end(self, run_id: str, workflow: dict[str, Any], status: str, notes: list[dict[str, Any]]) -> dict[str, Any]:
        self._db.update("workflow_runs", run_id, status=status, log=dumps(notes), finished_at=time.time())
        self._app.audit.log("automation", f"workflow '{workflow['name']}' {status}", actor="automation", target=workflow["id"], status="ok" if status == "done" else status, run_id=run_id, steps=len(notes))
        problem = next((n["text"] for n in notes if not n["ok"]), "")
        self._app.bus.publish("workflow.finished", run_id=run_id, id=workflow["id"], name=workflow["name"], status=status, problem=problem)
        if status == "failed":
            self._app.notify(f"'{workflow['name']}' did not finish", problem[:300], speak=False)
        return {"id": run_id, "status": status, "log": notes, "problem": problem}

    def cancel(self, run_id: str) -> bool:
        task = self.running.get(run_id)
        if task is None:
            return False
        self._app.permissions.cancel_pending(run_id)
        task.cancel()
        return True

    def cancel_all(self) -> int:
        return sum(self.cancel(r) for r in list(self.running))

    def _on_estop(self) -> None:
        loop = self._app.loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(self.cancel_all)

    # -- the clock ----------------------------------------------------------------------------
    async def clock(self) -> None:
        for row in self._db.query("SELECT id FROM workflows WHERE enabled=1 AND trigger LIKE '%\"start\"%'"):
            if self.get(row["id"])["trigger"]["kind"] == "start":
                self._try(row["id"], "start of JARVIS")
        while True:
            try:
                self.tick()
                if time.monotonic() - self._last_look >= _FILE_EVERY and not self._app.estop.active:  # new files are noticed after the stop
                    self._last_look = time.monotonic()
                    await asyncio.to_thread(self._look_for_files)
            except Exception:
                log.exception("the clock of the workflows failed")
            soon = self._db.scalar("SELECT min(next_run_at) FROM workflows WHERE enabled=1 AND next_run_at IS NOT NULL")
            wait = min(_FILE_EVERY, max(0.05, soon - time.time()) if soon else _FILE_EVERY)
            self._wake.clear()
            try:
                async with asyncio.timeout(wait):
                    await self._wake.wait()
            except TimeoutError:
                continue

    def tick(self, now: float | None = None) -> None:
        """Starts what is due. Works by the wall clock, so a computer that slept catches up when it wakes."""
        now = now or time.time()
        for row in self._db.query("SELECT id, trigger, next_run_at FROM workflows WHERE enabled=1 AND next_run_at IS NOT NULL AND next_run_at<=?", (now,)):
            trigger = json.loads(row["trigger"])
            following = next_time(trigger, datetime.fromtimestamp(now)) if trigger["kind"] != "once" else None
            self._db.update("workflows", row["id"], next_run_at=following.timestamp() if following else None, **({"enabled": 0} if trigger["kind"] == "once" else {}))
            late = now - row["next_run_at"]
            limit = LATE if trigger["kind"] != "interval" else int(trigger["minutes"]) * 60
            stopped, workflow = self._app.estop.active, self.get(row["id"])
            if workflow["reminder"]:
                if stopped:  # it only shows the owner's own words, and an alarm must ring whatever else is stopped
                    args = workflow["steps"][0]["args"]
                    self._app.notify("Reminder", args["text"], alarm=bool(args.get("alarm")))
                    self._changed(row["id"])
                    continue
            elif stopped or late > limit:
                why = "The emergency stop was on." if stopped else f"The computer was off or asleep {late / 3600:.1f} hours too long."
                self._db.insert("workflow_runs", {"id": new_id("wfr"), "workflow_id": row["id"], "trigger": "schedule", "status": "missed", "log": dumps([{"step": 0, "what": "", "ok": False, "text": why, "ms": 0}]), "started_at": now, "finished_at": now})
                self._changed(row["id"])
                continue
            self._try(row["id"], "schedule")

    def _try(self, workflow_id: str, trigger: str, file: str = "") -> None:
        try:
            self.start(workflow_id, trigger, file)
        except ToolError as exc:
            self._app.audit.log("automation", f"workflow not started: {exc}", actor="automation", target=workflow_id, status="failed")

    def _look_for_files(self) -> None:
        """New files that have stopped growing. What was there before the workflow was switched on does not count."""
        for row in self._db.query("SELECT id, trigger FROM workflows WHERE enabled=1 AND trigger LIKE '%\"file\"%'"):
            trigger = json.loads(row["trigger"])
            if trigger["kind"] != "file" or not self._app.path_policy.allowed(trigger["folder"]):
                continue
            pattern = (trigger.get("pattern") or "*").lower()
            try:
                now = {str(p): (p.stat().st_size, p.stat().st_mtime) for p in Path(trigger["folder"]).iterdir() if p.is_file() and fnmatch.fnmatchcase(p.name.lower(), pattern) and not p.name.lower().endswith((".part", ".crdownload", ".tmp", ".download"))}
            except OSError:
                continue
            before = self._seen.get(row["id"])
            if before is None:
                self._seen[row["id"]] = now
                continue
            ready = [f for f, state in now.items() if state[0] and before.get(f) == state and f in self._fresh(row["id"])]
            for file in [f for f in now if f not in before]:
                self._fresh(row["id"]).add(file)
            self._seen[row["id"]] = now
            for file in ready[:1]:  # one at a time; the next one follows with the next look
                self._fresh(row["id"]).discard(file)
                loop = self._app.loop
                if loop and not loop.is_closed():
                    loop.call_soon_threadsafe(self._try, row["id"], f"new file {Path(file).name}", file)

    def _fresh(self, workflow_id: str) -> set[str]:
        waiting: dict[str, set[str]] = self.__dict__.setdefault("_waiting", {})
        return waiting.setdefault(workflow_id, set())


def _fill(value: Any, blanks: dict[str, str]) -> Any:
    if isinstance(value, str):
        return _BLANKS.sub(lambda m: blanks[m[1]], value)
    if isinstance(value, dict):
        return {k: _fill(v, blanks) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, blanks) for v in value]
    return value
