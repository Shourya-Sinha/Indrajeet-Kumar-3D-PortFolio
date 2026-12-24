"""Tools for workflows, reminders and notices."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from pydantic import Field, model_validator

from ..automation.when import describe, duration, split_schedule
from ..security.levels import EXEC, WRITE, Assessment, Level
from .base import NoParams, Params, Tool, ToolContext, ToolError, ToolResult


class StepParams(Params):
    tool: str = Field("", description="Tool name, for an exact action")
    args: dict[str, Any] = Field(default_factory=dict)
    ask: str = Field("", description="Or a request in words", max_length=2000)
    wait_s: float = Field(0, ge=0, le=3600)
    keep_going: bool = Field(False, description="Go on if this step fails")

    @model_validator(mode="after")
    def _one(self) -> StepParams:
        if sum((bool(self.tool), bool(self.ask), bool(self.wait_s))) != 1:
            raise ValueError("a step has exactly one of tool, ask or wait_s")
        return self


class CreateParams(Params):
    name: str = Field(min_length=2, max_length=80)
    steps: list[StepParams] = Field(min_length=1, max_length=30, description='Such as {"tool":"app_open","args":{"name":"VS Code"}}, web_open {url}, path_open {path}, notify {text}, terminal_run {command}, project_test, or {"ask":"Summarize the news about AI"}')
    when: str = Field("", description="'every weekday at 9:00', 'tomorrow 17:00', 'every 30 minutes', 'at start', or empty for on request", max_length=200)
    phrase: str = Field("", description="Words that start it when spoken, such as 'work mode'", max_length=60)
    folder: str = Field("", description="Start when a new file arrives in this folder; steps can use {file}", max_length=400)
    pattern: str = Field("*", max_length=60)
    ask_each_time: bool = Field(False, description="Ask for risky steps on every run")


class NameParams(Params):
    workflow: str = Field(description="Name or ID", max_length=80)


class RunParams(Params):
    workflow: str = Field(description="Name or ID", max_length=80)


class UpdateParams(Params):
    workflow: str = Field(description="Name or ID", max_length=80)
    enabled: bool | None = None
    when: str = Field("", max_length=200)
    name: str = Field("", max_length=80)


class ReminderParams(Params):
    text: str = Field(description="What to remind of", min_length=1, max_length=300)
    when: str = Field(description="'in 10 minutes', 'tomorrow 9:00', 'every day 8:00'", max_length=120)
    alarm: bool = Field(False, description="Ring as well, for waking up and timers")


class NotifyParams(Params):
    text: str = Field(min_length=1, max_length=500)
    speak: bool = True
    alarm: bool = False


class SaveParams(Params):
    """From the owner's own form."""

    id: str = Field("", max_length=40)
    name: str = Field(min_length=2, max_length=80)
    steps: list[StepParams] = Field(min_length=1, max_length=30)
    trigger: dict[str, Any]
    approve: bool = False
    enabled: bool = True


def _trigger(p: CreateParams) -> dict[str, Any]:
    if p.folder:
        trigger: dict[str, Any] = {"kind": "file", "folder": p.folder, "pattern": p.pattern or "*"}
    else:
        trigger = _when(p.when) if p.when.strip() else {"kind": "manual"}
    if p.phrase.strip():
        trigger["phrase"] = " ".join(p.phrase.split())
    return trigger


def _when(text: str) -> dict[str, Any]:
    low = text.strip().lower()
    if low in ("manual", "on request", "never", "by hand"):
        return {"kind": "manual"}
    if re.fullmatch(r"(?:at |on |when )?(?:jarvis )?(?:start|startup|start ?up|jarvis starts)", low):
        return {"kind": "start"}
    if re.fullmatch(r"(?:at )?\d{1,2}:\d{2}", low):
        low = f"at {low.removeprefix('at ')}"
    _, trigger = split_schedule(low)
    if trigger is None:
        raise ToolError(f"'{text}' is not a time JARVIS understands. Write it like 'tomorrow 17:00', 'every weekday at 9:00' or 'in 20 minutes'.")
    return trigger


async def _assess_create(p: CreateParams, ctx: ToolContext) -> Assessment:
    trigger = _trigger(p)
    meaning = await ctx.app.automation.check([s.model_dump() for s in p.steps])
    without = [m["text"] for m in meaning if m["approvable"] and not p.ask_each_time]
    asks = [m["text"] for m in meaning if m.get("asks") and m["text"] not in without]
    detail: dict[str, Any] = {"starts": describe(trigger) + (f", or when you say '{trigger['phrase']}'" if trigger.get("phrase") else ""), "steps": [f"{m['step']}. {m['text']}" + (f" ({m['note']})" if m.get("note") else "") for m in meaning]}
    if without:
        detail["runs without asking again"] = without
    if asks:
        detail["asks every time"] = asks
    return Assessment(Level.ELEVATED, f"Save the workflow '{p.name}'", p.name, effects=frozenset({WRITE}), detail=detail)


async def workflow_create(p: CreateParams, ctx: ToolContext) -> ToolResult:
    saved = await ctx.app.automation.save(p.name, [s.model_dump(exclude_defaults=True) for s in p.steps], _trigger(p), approve=not p.ask_each_time)
    return ToolResult(f"Saved the workflow '{saved['name']}': runs {saved['when']}", data={"workflow": saved["id"], "when": saved["when"], "next": saved["next_run_at"]})


async def workflow_list(_p: NoParams, ctx: ToolContext) -> ToolResult:
    rows = ctx.app.automation.list()
    lines = [f"{'Reminder' if w['reminder'] else 'Workflow'} '{w['name']}' ({w['id']}), {w['when']}{'' if w['enabled'] else ', switched off'}: {len(w['steps'])} step{'s' if len(w['steps']) != 1 else ''}" for w in rows]
    active = sum(w["enabled"] for w in rows)
    return ToolResult(f"{len(rows)} workflows and reminders, {active} of them active", "\n".join(lines) or "Nothing is saved yet.", {"workflows": [{k: w[k] for k in ("id", "name", "when", "enabled", "reminder")} for w in rows]})


def _assess_run(p: RunParams, ctx: ToolContext) -> Assessment:
    workflow = ctx.app.automation.find(p.workflow)
    return Assessment(Level.NORMAL, f"Run the workflow '{workflow['name']}'", workflow["id"], f"workflow:{workflow['id']}", frozenset({EXEC}))


async def workflow_run(p: RunParams, ctx: ToolContext) -> ToolResult:
    app = ctx.app
    workflow = app.automation.find(p.workflow)
    run_id, task = app.automation.start(workflow["id"], ctx.who.source)
    # A step in words needs a free place among the running requests, and this one may hold the last.
    waits = 3 if ctx.who.run_id and any(step.get("ask") for step in workflow["steps"]) else 60
    try:
        done, _ = await asyncio.wait({task}, timeout=waits)
    except asyncio.CancelledError:
        app.automation.cancel(run_id)
        raise
    if not done:
        return ToolResult(f"'{workflow['name']}' is running. Its result appears under Automation", data={"run": run_id})
    if task.cancelled():
        return ToolResult(f"'{workflow['name']}' was stopped", data={"run": run_id}, ok=False)
    result = task.result()
    text = "\n".join(f"{n['step']}. {'ok' if n['ok'] else 'FAILED'}: {n['text']}" for n in result["log"])
    return ToolResult(f"'{workflow['name']}' finished" if result["status"] == "done" else f"'{workflow['name']}' stopped: {result['problem'][:200]}", text, {"run": run_id, "status": result["status"]}, ok=result["status"] == "done")


async def _assess_update(p: UpdateParams, ctx: ToolContext) -> Assessment:
    workflow = ctx.app.automation.find(p.workflow)
    changes = [t for t, on in ((f"new time: {describe(_when(p.when))}" if p.when else "", bool(p.when)), ("switch on" if p.enabled else "switch off", p.enabled is not None), (f"new name: {p.name}", bool(p.name))) if on]
    if not changes:
        raise ToolError("Nothing to change was given.")
    harmless = p.enabled is False and not p.when and not p.name
    return Assessment(Level.NORMAL if harmless or workflow["reminder"] else Level.ELEVATED, f"Change '{workflow['name']}': {', '.join(changes)}", workflow["id"], effects=frozenset({WRITE}))


async def workflow_update(p: UpdateParams, ctx: ToolContext) -> ToolResult:
    automation = ctx.app.automation
    workflow = automation.find(p.workflow)
    if p.when or p.name:
        trigger = {**_when(p.when), **({"phrase": workflow["trigger"]["phrase"]} if workflow["trigger"].get("phrase") else {})} if p.when else workflow["trigger"]
        workflow = await automation.save(p.name or workflow["name"], workflow["steps"], trigger, workflow_id=workflow["id"], approve=None, enabled=workflow["enabled"], description=workflow["description"])
    if p.enabled is not None:
        workflow = automation.enable(workflow["id"], p.enabled)
    return ToolResult(f"'{workflow['name']}' now runs {workflow['when']}" if workflow["enabled"] else f"'{workflow['name']}' is switched off", data={"workflow": workflow["id"]})


def _assess_delete(p: NameParams, ctx: ToolContext) -> Assessment:
    workflow = ctx.app.automation.find(p.workflow)
    return Assessment(Level.NORMAL if workflow["reminder"] else Level.ELEVATED, f"Delete '{workflow['name']}'", workflow["id"], effects=frozenset({WRITE}))


async def workflow_delete(p: NameParams, ctx: ToolContext) -> ToolResult:
    workflow = ctx.app.automation.find(p.workflow)
    ctx.app.automation.delete(workflow["id"])
    return ToolResult(f"Deleted '{workflow['name']}'")


async def reminder_set(p: ReminderParams, ctx: ToolContext) -> ToolResult:
    minutes = duration(p.when) if not re.search(r"(?i)every|har |हर", p.when) else None
    text = p.when if minutes is None or re.search(r"(?i)\b(?:in|after|baad|mein)\b|बाद|में", p.when) else f"in {p.when}"
    trigger = _when(text)
    saved = await ctx.app.automation.save(p.text, [{"tool": "notify", "args": {"text": p.text, **({"alarm": True} if p.alarm else {})}}], trigger, description="reminder")
    return ToolResult(f"The alarm rings {saved['when']}" if p.alarm else f"I will remind you {saved['when']}: {p.text}", data={"workflow": saved["id"], "when": saved["when"]})


async def notify(p: NotifyParams, ctx: ToolContext) -> ToolResult:
    ctx.app.notify("Reminder" if ctx.who.source == "automation" else "JARVIS", p.text, speak=p.speak, alarm=p.alarm)
    return ToolResult(f"Showed: {p.text}")


async def workflow_save(p: SaveParams, ctx: ToolContext) -> ToolResult:
    saved = await ctx.app.automation.save(p.name, [s.model_dump(exclude_defaults=True) for s in p.steps], dict(p.trigger), workflow_id=p.id, approve=p.approve, enabled=p.enabled)
    return ToolResult(f"Saved the workflow '{saved['name']}'", data={"workflow": saved["id"]})


def _assess_save(p: SaveParams, _ctx: ToolContext) -> Assessment:
    return Assessment(Level.ELEVATED, f"Save the workflow '{p.name}'", p.name, effects=frozenset({WRITE}))


def tools() -> list[Tool]:
    common: dict[str, Any] = {"category": "automation", "method": "in process"}
    return [
        Tool("workflow_create", "Save a workflow", "Save steps that run on request, at a time, or when a file arrives. The owner confirms it.", CreateParams, Level.ELEVATED, workflow_create, assess=_assess_create, **common),
        Tool("workflow_list", "List workflows", "Saved workflows and reminders.", NoParams, Level.READ, workflow_list, **common),
        Tool("workflow_run", "Run a workflow", "Run a saved workflow now.", RunParams, Level.NORMAL, workflow_run, assess=_assess_run, timeout_s=90, **common),
        Tool("workflow_update", "Change a workflow", "Switch a workflow on or off, or change its time or name.", UpdateParams, Level.ELEVATED, workflow_update, assess=_assess_update, **common),
        Tool("workflow_delete", "Delete a workflow", "Delete a workflow or reminder.", NameParams, Level.ELEVATED, workflow_delete, assess=_assess_delete, **common),
        Tool("reminder_set", "Set a reminder", "Remind the owner of something at a time, with a notice and by voice.", ReminderParams, Level.NORMAL, reminder_set, **common),
        Tool("notify", "Show a notice", "Show the owner a short notice and speak it.", NotifyParams, Level.NORMAL, notify, **common),
        Tool("workflow_save", "Save from the form", "Save a workflow the owner wrote in the control panel.", SaveParams, Level.ELEVATED, workflow_save, assess=_assess_save, owner_only=True, **common),
    ]  # fmt: skip
