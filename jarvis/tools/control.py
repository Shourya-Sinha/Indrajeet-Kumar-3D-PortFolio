"""Clock, delegation and model control for agents."""

from __future__ import annotations

import time
from typing import Literal

from pydantic import Field

from ..agents.definitions import AGENTS, DELEGATES
from ..security.levels import WRITE, Assessment, Level
from .base import NoParams, Params, Tool, ToolContext, ToolError, ToolResult


class DelegateParams(Params):
    agent: Literal["desktop", "coding", "security", "vision", "research", "file", "automation", "memory", "models"]
    task: str = Field(description="Complete task description; the agent sees nothing else", min_length=5, max_length=4000)


class ModelParams(Params):
    model_id: str = Field(description="Model ID from model_status")


class DownloadParams(Params):
    name: str = Field(description="Ollama model name, for example from the library page")


class RoutingParams(Params):
    mode: Literal["auto", "local_only", "allow_cloud"]


async def clock(_p: NoParams, ctx: ToolContext) -> ToolResult:
    return ToolResult(time.strftime("It is %H:%M on %A, %d %B %Y."), data={"time": time.strftime("%H:%M"), "date": time.strftime("%Y-%m-%d")})


async def delegate(p: DelegateParams, ctx: ToolContext) -> ToolResult:
    run = ctx.scratch.get("run")
    if run is None:
        raise ToolError("Only an agent can delegate.")
    text = await ctx.app.orchestrator.delegate(run, p.agent, p.task, ctx.scratch.get("depth", 0))
    # The answer may contain what the specialist read, so it stays marked like its sources.
    return ToolResult(f"{AGENTS[p.agent].name} finished", text, untrusted="agent report" if run.who.tainted else "", private=", ".join(sorted(run.private)))


async def model_status(_p: NoParams, ctx: ToolContext) -> ToolResult:
    app = ctx.app
    rows = app.router.overview()
    lines = []
    for m in rows:
        quota = m["official_quota"]
        left = f", {quota['remaining']} requests left ({quota['source']})" if quota and quota.get("remaining") is not None else ""
        state = {"ready": "ready", "untried": "set up, not used yet"}.get(m["state"], m["why"])
        lines.append(f"{m['id']} [{m['locality']}, {', '.join(m['roles'])}]: {state}. {m['used_today'].get('requests', 0)} requests today{left}")
    routing = app.settings.current.routing
    head = f"Mode: {routing.mode}{', local only' if routing.local_only else ''}. Data policy for cloud: {routing.private_data_to_cloud}."
    return ToolResult(f"{sum(m['usable'] for m in rows)} of {len(rows)} models ready", head + "\n" + "\n".join(lines), {"models": len(rows)})


async def model_select(p: ModelParams, ctx: ToolContext) -> ToolResult:
    if not ctx.app.settings.current.model(p.model_id):
        raise ToolError(f"There is no model '{p.model_id}'. Use model_status for the list.")
    ctx.app.settings.update({"routing": {"mode": "manual", "manual_model": p.model_id}})
    return ToolResult(f"Now using only {p.model_id}")


def _assess_setting(summary: str):
    return lambda p, ctx: Assessment(Level.ELEVATED, summary.format(**p.model_dump()), effects=frozenset({WRITE}))


async def model_test(p: ModelParams, ctx: ToolContext) -> ToolResult:
    try:
        result = await ctx.app.models.test(p.model_id)
    except KeyError as exc:
        raise ToolError(str(exc.args[0])) from exc
    if not result["ok"]:
        return ToolResult(f"{p.model_id} failed: {result['error']}", ok=False, data=result)
    return ToolResult(f"{p.model_id} works, first reply after {result.get('ttft_ms', 0)} ms", data=result)


async def model_download(p: DownloadParams, ctx: ToolContext) -> ToolResult:
    try:
        job = ctx.app.models.pull(p.name)
    except (KeyError, ValueError) as exc:
        raise ToolError(str(exc.args[0])) from exc
    return ToolResult(f"Downloading {p.name}. Progress is on the AI Models page.", data={"job": job})


async def routing_set(p: RoutingParams, ctx: ToolContext) -> ToolResult:
    patch = {"auto": {"mode": "auto"}, "local_only": {"local_only": True}, "allow_cloud": {"local_only": False}}[p.mode]
    ctx.app.settings.update({"routing": patch})
    return ToolResult({"auto": "Model choice is automatic", "local_only": "Only local models are used now", "allow_cloud": "Cloud models may be used again"}[p.mode])


def tools() -> list[Tool]:
    common = {"category": "models", "method": "in process"}
    agents = ", ".join(DELEGATES)
    return [
        Tool("clock", "Clock", "Current local time and date.", NoParams, Level.READ, clock, "system", "in process"),
        Tool("delegate", "Ask a specialist", f"Hand a task to a specialist agent and get its report. Agents: {agents}.", DelegateParams, Level.READ, delegate, "agents", "in process", timeout_s=7200, serial=True),
        Tool("model_status", "Model status", "Configured models with availability, today's usage and official quota.", NoParams, Level.READ, model_status, **common),
        Tool("model_select", "Use one model", "Use only this model until automatic choice is turned on again.", ModelParams, Level.ELEVATED, model_select, assess=_assess_setting("Use only the model {model_id}"), **common),
        Tool("model_test", "Test a model", "Send one small real request to a model.", ModelParams, Level.NORMAL, model_test, timeout_s=240, **common),
        Tool("model_download", "Download a model", "Download or update a local Ollama model.", DownloadParams, Level.ELEVATED, model_download, assess=_assess_setting("Download the local model {name}"), **common),
        Tool("routing_set", "Model choice", "Switch between automatic choice, local only, and allowing cloud models.", RoutingParams, Level.ELEVATED, routing_set, assess=_assess_setting("Change model choice to {mode}"), **common),
    ]  # fmt: skip
