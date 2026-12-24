"""Memory tools for agents, and search over the owner's indexed notes."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from ..memory.store import KINDS, MemoryError_
from ..security.levels import WRITE, Assessment, Level
from .base import Params, Tool, ToolContext, ToolError, ToolResult


class SaveParams(Params):
    text: str = Field(description="What to remember, as one clear sentence", min_length=1, max_length=4000)
    kind: Literal["preference", "instruction", "fact", "architecture", "knowledge", "working"] = "fact"


class SearchParams(Params):
    query: str = Field(min_length=1, max_length=300)


class DeleteParams(Params):
    memory_id: str


async def memory_save(p: SaveParams, ctx: ToolContext) -> ToolResult:
    project = ctx.app.settings.current.active_project or ""
    scope = project if p.kind in ("architecture", "knowledge") else ""
    try:
        saved = ctx.app.memory.add(p.kind, p.text, scope=scope, source=ctx.who.actor)
    except MemoryError_ as exc:
        raise ToolError(f"Not saved: {exc}.") from exc
    return ToolResult(f"I'll remember: {saved['content'][:160]}", data={"id": saved["id"], "kind": saved["kind"]})


def _assess_save(p: SaveParams, ctx: ToolContext) -> Assessment:
    # What is remembered comes back in later requests as the owner's own knowledge. A web page or document must not be able to plant it.
    ask = "this task has read outside content, and this would count as known in later requests" if ctx.who.tainted else ""
    return Assessment(Level.NORMAL, f"Remember ({KINDS[p.kind].lower()}): {p.text[:120]}", effects=frozenset({WRITE}), detail={"text": p.text}, ask=ask)


async def memory_search(p: SearchParams, ctx: ToolContext) -> ToolResult:
    found = await ctx.app.memory.search(p.query, scope=ctx.app.settings.current.active_project or "", limit=8)
    lines = [f"[{m['id']}] ({m['kind']}) {m['content']}" for m in found]
    label = "sensitive memories" if any(m["sensitive"] for m in found) else ""
    return ToolResult(f"Found {len(found)} memories", "\n".join(lines) or "Nothing matches.", {"memories": found}, private=label)


async def memory_delete(p: DeleteParams, ctx: ToolContext) -> ToolResult:
    ctx.app.memory.delete(p.memory_id)
    return ToolResult("Forgotten")


def _assess_delete(p: DeleteParams, ctx: ToolContext) -> Assessment:
    try:
        memory = ctx.app.memory.get(p.memory_id)
    except KeyError as exc:
        raise ToolError(str(exc.args[0])) from exc
    return Assessment(Level.ELEVATED, f"Forget: {memory['content'][:120]}", p.memory_id, effects=frozenset({WRITE}))


async def notes_search(p: SearchParams, ctx: ToolContext) -> ToolResult:
    if not ctx.app.documents.folders():
        raise ToolError("No notes folder is indexed yet. Add one on the Memory page.")
    found = ctx.app.documents.search(p.query)
    text = "\n\n".join(f"[{f['title']}, part {f['part']}]\n{f['text']}" for f in found)
    return ToolResult(f"Found {len(found)} passages in your notes", text or "Nothing matches.", {"hits": [{k: f[k] for k in ("title", "path", "part")} for f in found]}, untrusted="your notes", private="your notes")


def tools() -> list[Tool]:
    common = {"category": "memory", "method": "in process"}
    return [
        Tool("memory_save", "Remember", "Save something the owner wants remembered across conversations.", SaveParams, Level.NORMAL, memory_save, assess=_assess_save, audit="summary", **common),
        Tool("memory_search", "Search memory", "Search what the owner asked JARVIS to remember.", SearchParams, Level.READ, memory_search, **common),
        Tool("memory_delete", "Forget", "Delete one memory by its ID.", DeleteParams, Level.ELEVATED, memory_delete, assess=_assess_delete, **common),
        Tool("notes_search", "Search notes", "Search the text of the owner's indexed notes and documents.", SearchParams, Level.READ, notes_search, **common),
    ]  # fmt: skip
