"""The addresses the control panel talks to. Reading is direct; everything that acts goes through the tool executor."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import platform
import string
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import psutil
from fastapi import APIRouter, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .. import __version__
from ..agents.definitions import AGENTS
from ..config.settings import ROLES, Settings
from ..core.db import new_id
from ..memory import backup
from ..seclab.service import STATEMENT
from ..tools.base import ToolError, ToolResult
from ..tools.files import SKIP_DIRS

if TYPE_CHECKING:
    from ..runtime import Jarvis
    from .auth import Sessions

SECRET_NAMES = ("search:tavily", "search:brave")
# Changed only by their own controls, which check more than a settings form can.
MANAGED = {"providers", "models", "roles", "version"}


class Body(BaseModel):
    """What a request may contain. An unknown field is an error, so a typo in the panel never passes silently."""

    model_config = ConfigDict(extra="forbid")


class Pair(Body):
    code: str = Field(max_length=40)
    label: str = Field("", max_length=120)


class Ask(Body):
    text: str = Field(min_length=1, max_length=60_000)
    conversation_id: str | None = None
    agent: str = ""
    source: Literal["text", "voice"] = "text"


class Call(Body):
    args: dict[str, Any] = Field(default_factory=dict)
    wait_s: float = Field(20, ge=0, le=60)


class Answer(Body):
    approve: bool
    scope: Literal["once", "run", "session"] = "once"
    confirm: str = Field("", max_length=200)


class Text(Body):
    text: str = Field("", max_length=2000)


class Title(Body):
    title: str = Field(min_length=1, max_length=120)


class Policy(Body):
    policy: Literal["allow", "ask", "deny", "default"]


class Secret(Body):
    value: str = Field(min_length=4, max_length=500)


class NewProvider(Body):
    preset: str
    key: str = Field("", max_length=500)
    name: str = Field("", max_length=80)
    base_url: str = Field("", max_length=300)


class NewModel(Body):
    provider: str
    model: str = Field(min_length=1, max_length=200)
    fields: dict[str, Any] = Field(default_factory=dict)


class ModelRef(Body):
    id: str = Field(min_length=1, max_length=260)
    patch: dict[str, Any] = Field(default_factory=dict)
    model: str = Field("", max_length=200)


class Chain(Body):
    role: str
    chain: list[str] = Field(max_length=30)


class Name(Body):
    name: str = Field(min_length=1, max_length=300)


class NewMemory(Body):
    kind: str
    content: str = Field(min_length=1, max_length=8000)
    title: str = Field("", max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=20)
    pinned: bool = False
    sensitive: bool | None = None


class Talk(Body):
    action: Literal["down", "up", "toggle", "cancel", "quiet", "mute", "unmute"]


class Speech(Body):
    kind: Literal["wake", "stt", "tts"]
    item: str = Field(max_length=80)


def shown(result: ToolResult, call_id: str) -> dict[str, Any]:
    return {
        "call_id": call_id, "done": True, "ok": result.ok, "summary": result.summary, "content": result.content, "data": result.data, "untrusted": result.untrusted,
        "images": [f"data:{i.mime};base64,{base64.b64encode(i.data).decode()}" for i in result.images],
    }  # fmt: skip


def build(app: Jarvis, sessions: Sessions, shutdown: asyncio.Event) -> APIRouter:
    r = APIRouter()
    db = app.db

    # -- pairing and the start of the panel ------------------------------------------------------
    @r.get("/hello")
    async def hello(request: Request) -> dict[str, Any]:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        return {"app": "JARVIS", "version": __version__, "paired": scheme == "Bearer" and sessions.check(token) is not None}

    @r.post("/session")
    async def pair(body: Pair) -> dict[str, str]:
        token = sessions.redeem(body.code, body.label)
        if token is None:
            raise PermissionError("This code is wrong or used up. Run 'jarvis link' for a new one.")
        return {"token": token}

    @r.delete("/session")
    async def leave(request: Request) -> dict[str, bool]:
        sessions.end(request.state.token)
        return {"ok": True}

    @r.get("/sessions")
    async def browsers(request: Request) -> list[dict[str, Any]]:
        return sessions.list(request.state.token)

    @r.delete("/sessions")
    async def others(request: Request) -> dict[str, int]:
        return {"ended": sessions.end_others(request.state.token)}

    @r.post("/link")
    async def link() -> dict[str, str]:
        return {"code": sessions.new_code()}

    @r.post("/shutdown")
    async def stop_server() -> dict[str, bool]:
        shutdown.set()
        return {"ok": True}

    @r.get("/boot")
    async def boot() -> dict[str, Any]:
        """Everything the panel needs to draw itself once."""
        s = app.settings.current
        return {
            "version": __version__, "seq": app.bus.last_seq, "platform": sys.platform, "settings": s.model_dump(mode="json", exclude=MANAGED), "hardware": app.hardware, "estop": app.estop.state(), "approvals": app.permissions.pending(), "grants": app.permissions.grants(),
            "voice": app.voice.status(), "conversation": app.orchestrator.current, "runs": [{"id": x.id, "conversation_id": x.conversation_id, "text": x.text, "agent": x.agent, "status": x.status, "source": x.source, "created_at": x.created_at} for x in app.orchestrator.runs.values()],
            "agents": [{"id": a.id, "name": a.name, "description": a.description, "role": a.role, "tools": list(a.tools)} for a in AGENTS.values()], "projects": app.projects.list(), "actions": db.query("SELECT id, run_id, tool, actor, level, status, summary, target, started_at, duration_ms FROM tool_calls ORDER BY started_at DESC LIMIT 12"), "models_ready": sum(m["usable"] for m in app.router.overview()), "models": len(s.models),
            "recovered": app.settings.recovered_from or "", "store": app.secrets.backend_name,
        }  # fmt: skip

    # -- requests and conversations ----------------------------------------------------------------
    @r.post("/ask")
    async def ask(body: Ask) -> dict[str, str]:
        run = app.orchestrator.submit(body.text, source=body.source, conversation_id=body.conversation_id, agent=body.agent)
        return {"run_id": run.id, "conversation_id": run.conversation_id}

    @r.post("/runs/{run_id}/cancel")
    async def cancel(run_id: str) -> dict[str, bool]:
        return {"ok": app.orchestrator.cancel(run_id)}

    @r.post("/stop")
    async def stop_all() -> dict[str, int]:
        """Ends what is running. Unlike the emergency stop, new requests work at once."""
        count = app.orchestrator.cancel_all() + app.automation.cancel_all()
        app.executor.cancel_all()
        app.processes.kill_all()
        app.voice.quiet()
        return {"stopped": count}

    @r.get("/runs")
    async def runs(limit: int = 60) -> list[dict[str, Any]]:
        return db.query("SELECT id, conversation_id, source, text, agent, status, provider, model, steps, tokens_in, tokens_out, created_at, started_at, finished_at, error FROM runs ORDER BY created_at DESC LIMIT ?", (min(limit, 500),))

    @r.get("/runs/{run_id}")
    async def run_detail(run_id: str) -> dict[str, Any]:
        row = db.one("SELECT * FROM runs WHERE id=?", (run_id,))
        if row is None:
            raise KeyError("There is no such request.")
        calls = db.query("SELECT * FROM tool_calls WHERE run_id=? ORDER BY started_at", (run_id,))
        return {**row, "calls": [{**c, "args": _loads(c["args"])} for c in calls]}

    @r.get("/conversations")
    async def conversations(query: str = "", limit: int = 60) -> list[dict[str, Any]]:
        if query.strip():
            like = f"%{query.strip()}%"
            return db.query("SELECT DISTINCT c.id, c.title, c.created_at, c.updated_at FROM conversations c JOIN messages m ON m.conversation_id=c.id WHERE c.title LIKE ? OR m.content LIKE ? ORDER BY c.updated_at DESC LIMIT ?", (like, like, min(limit, 200)))
        return db.query("SELECT id, title, created_at, updated_at FROM conversations ORDER BY updated_at DESC LIMIT ?", (min(limit, 200),))

    @r.get("/conversations/{conversation_id}")
    async def conversation(conversation_id: str) -> dict[str, Any]:
        row = db.one("SELECT * FROM conversations WHERE id=?", (conversation_id,))
        if row is None:
            raise KeyError("There is no such conversation.")
        app.orchestrator.current = conversation_id  # what is open on the screen is what a spoken request continues
        messages = db.query("SELECT id, run_id, role, content, meta, created_at FROM messages WHERE conversation_id=? ORDER BY created_at DESC LIMIT 300", (conversation_id,))
        calls = db.query("SELECT id, run_id, tool, level, status, summary, target, started_at, duration_ms FROM tool_calls WHERE run_id IN (SELECT id FROM runs WHERE conversation_id=?) ORDER BY started_at", (conversation_id,))
        return {**row, "messages": [{**m, "meta": _loads(m["meta"])} for m in reversed(messages)], "calls": calls}

    @r.post("/conversations/new")
    async def new_conversation() -> dict[str, bool]:
        app.orchestrator.current = None
        return {"ok": True}

    @r.patch("/conversations/{conversation_id}")
    async def rename(conversation_id: str, body: Title) -> dict[str, bool]:
        return {"ok": bool(db.update("conversations", conversation_id, title=body.title))}

    @r.delete("/conversations/{conversation_id}")
    async def forget_conversation(conversation_id: str) -> dict[str, bool]:
        for run in [x.id for x in app.orchestrator.runs.values() if x.conversation_id == conversation_id]:
            app.orchestrator.cancel(run)
        for memory in app.memory.list("summary", conversation_id):
            app.memory.delete(memory["id"])
        db.execute("DELETE FROM messages WHERE conversation_id=?", (conversation_id,))
        db.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))
        if app.orchestrator.current == conversation_id:
            app.orchestrator.current = None
        app.audit.log("memory", "conversation deleted", actor="owner", target=conversation_id)
        return {"ok": True}

    # -- permissions ---------------------------------------------------------------------------------
    @r.post("/estop")
    async def estop(body: Text) -> dict[str, Any]:
        app.estop.trigger(body.text or "pressed in the control panel")
        return app.estop.state()

    @r.post("/estop/reset")
    async def estop_reset() -> dict[str, Any]:
        if problem := app.desktop.recent_input():
            raise PermissionError(problem)
        app.estop.reset()
        return app.estop.state()

    @r.get("/approvals")
    async def approvals(limit: int = 50) -> dict[str, Any]:
        rows = db.query("SELECT * FROM approvals ORDER BY requested_at DESC LIMIT ?", (min(limit, 300),))
        return {"pending": app.permissions.pending(), "recent": [{**a, "detail": _loads(a["detail"])} for a in rows]}

    @r.post("/approvals/{approval_id}")
    async def answer(approval_id: str, body: Answer) -> dict[str, Any]:
        if body.approve and (problem := app.desktop.recent_input()):
            raise PermissionError(problem)  # JARVIS can never press its own button
        return app.permissions.resolve(approval_id, body.approve, body.scope, body.confirm)

    @r.delete("/grants")
    async def revoke() -> dict[str, int]:
        return {"revoked": app.permissions.revoke_all()}

    @r.get("/tools")
    async def tools() -> list[dict[str, Any]]:
        return [t.describe(app) for t in app.tools.all()]

    @r.put("/tools/{tool_id}/policy")
    async def tool_policy(tool_id: str, body: Policy) -> dict[str, Any]:
        if app.tools.get(tool_id) is None:
            raise KeyError("There is no such tool.")
        overrides = {k: v for k, v in app.settings.current.permissions.overrides.items() if k != tool_id}
        if body.policy != "default":
            overrides[tool_id] = body.policy
        app.settings.update({"permissions": {"overrides": overrides}})
        app.audit.log("permission", f"rule for {tool_id}: {body.policy}", actor="owner", target=tool_id)
        return {"ok": True}

    @r.post("/tools/{tool_id}")
    async def use_tool(tool_id: str, body: Call) -> dict[str, Any]:
        """The owner presses a control. The same checks and records apply as for JARVIS itself."""
        call_id = new_id("call")
        task = app.spawn(app.executor.execute(tool_id, body.args, app.owner(), call_id=call_id), f"control {tool_id}")
        done, _ = await asyncio.wait({task}, timeout=body.wait_s)
        if not done:
            return {"call_id": call_id, "done": False}  # the result arrives as an event
        return shown(task.result(), call_id)

    @r.post("/calls/{call_id}/cancel")
    async def cancel_call(call_id: str) -> dict[str, bool]:
        return {"ok": app.executor.cancel(call_id)}

    @r.get("/calls/{call_id}")
    async def call(call_id: str) -> dict[str, Any]:
        row = db.one("SELECT * FROM tool_calls WHERE id=?", (call_id,))
        if row is None:
            raise KeyError("There is no such action.")
        return {**row, "args": _loads(row["args"])}

    # -- settings --------------------------------------------------------------------------------------
    @r.get("/settings")
    async def settings() -> dict[str, Any]:
        return {"values": app.settings.current.model_dump(mode="json", exclude=MANAGED), "schema": Settings.model_json_schema(), "secrets": {n: app.secrets.has(n) for n in SECRET_NAMES}, "home": str(app.paths.home), "store": app.secrets.backend_name, "recovered": app.settings.recovered_from or ""}

    @r.patch("/settings")
    async def change_settings(patch: dict[str, Any]) -> dict[str, Any]:
        if wrong := set(patch) & MANAGED:
            raise ValueError(f"{', '.join(sorted(wrong))} cannot be changed here.")
        if unknown := set(patch) - set(Settings.model_fields):
            raise ValueError(f"There is no setting {', '.join(sorted(unknown))}.")
        for root in (patch.get("files") or {}).get("roots") or []:
            folder = Path(str(root.get("path", ""))).expanduser()
            if not folder.is_absolute() or not await asyncio.to_thread(folder.is_dir):
                raise ValueError(f"{root.get('path')} is not a folder on this computer.")
            if folder.resolve() == Path(Path.home().anchor):
                raise ValueError("Choose a folder, not the whole system drive.")
        app.settings.update(patch)
        app.audit.log("settings", "settings changed", actor="owner", target=", ".join(sorted(patch)), fields=sorted(f"{k}.{x}" for k, v in patch.items() if isinstance(v, dict) for x in v))
        return app.settings.current.model_dump(mode="json", exclude=MANAGED)

    @r.put("/secrets/{name}")
    async def set_secret(name: str, body: Secret) -> dict[str, bool]:
        if name not in SECRET_NAMES:
            raise KeyError("There is no such key.")
        app.secrets.set(name, body.value.strip())
        app.audit.log("settings", "key saved", actor="owner", target=name)
        return {"ok": True}

    @r.delete("/secrets/{name}")
    async def drop_secret(name: str) -> dict[str, bool]:
        if name not in SECRET_NAMES:
            raise KeyError("There is no such key.")
        app.secrets.delete(name)
        app.audit.log("settings", "key deleted", actor="owner", target=name)
        return {"ok": True}

    @r.get("/folders")
    async def folders(path: str = "") -> dict[str, Any]:
        """Folder names for the picker, so the owner does not have to type paths."""

        def look() -> dict[str, Any]:
            if not path and sys.platform == "win32":
                return {"path": "", "parent": None, "folders": [{"name": f"{d}:\\", "path": f"{d}:\\"} for d in string.ascii_uppercase if Path(f"{d}:\\").exists()], "home": str(Path.home())}
            here = (Path(path).expanduser() if path else Path.home()).resolve()
            if not here.is_dir():
                raise ValueError(f"{path} is not a folder.")
            found = []
            try:
                for entry in os.scandir(here):
                    if entry.is_dir(follow_symlinks=False) and not entry.name.startswith((".", "$")) and entry.name.lower() not in SKIP_DIRS:
                        found.append({"name": entry.name, "path": entry.path})
            except PermissionError:
                raise ValueError(f"{here} may not be read.") from None
            return {"path": str(here), "parent": str(here.parent) if here.parent != here else ("" if sys.platform == "win32" else None), "folders": sorted(found, key=lambda f: f["name"].lower())[:500], "home": str(Path.home())}

        return await asyncio.to_thread(look)

    # -- models ------------------------------------------------------------------------------------------
    @r.get("/models")
    async def models() -> dict[str, Any]:
        s = app.settings.current
        roles = {role: {"chain": s.roles[role].chain if role in s.roles else [], "effective": [m.id for _, m in app.router.chain(role)]} for role in ROLES}
        return {"models": app.router.overview(), "providers": app.models.providers(), "roles": roles, "routing": s.routing.model_dump(mode="json"), "jobs": list(app.models.jobs.values())}

    @r.get("/models/catalog")
    async def catalog() -> dict[str, Any]:
        return app.models.catalog()

    @r.post("/providers")
    async def add_provider(body: NewProvider) -> dict[str, str]:
        return {"id": app.models.add_provider(body.preset, key=body.key.strip(), name=body.name, base_url=body.base_url)}

    @r.patch("/providers/{provider_id}")
    async def edit_provider(provider_id: str, patch: dict[str, Any]) -> dict[str, bool]:
        app.models.update_provider(provider_id, patch)
        return {"ok": True}

    @r.delete("/providers/{provider_id}")
    async def drop_provider(provider_id: str) -> dict[str, bool]:
        app.models.remove_provider(provider_id)
        return {"ok": True}

    @r.post("/providers/{provider_id}/check")
    async def check_provider(provider_id: str) -> dict[str, Any]:
        return await app.models.check_provider(provider_id)

    @r.get("/providers/{provider_id}/models")
    async def provider_models(provider_id: str) -> list[dict[str, Any]]:
        from ..providers.types import ProviderError

        try:
            return await app.models.remote_models(provider_id)
        except ProviderError as exc:
            raise ValueError(str(exc)) from exc

    @r.post("/models")
    async def add_model(body: NewModel) -> dict[str, str]:
        return {"id": app.models.add_model(body.provider, body.model, **body.fields)}

    @r.post("/models/update")
    async def edit_model(body: ModelRef) -> dict[str, bool]:
        app.models.update_model(body.id, body.patch)
        return {"ok": True}

    @r.post("/models/replace")
    async def replace_model(body: ModelRef) -> dict[str, str]:
        if not body.model.strip():
            raise ValueError("Name the new model.")
        return {"id": app.models.replace_model(body.id, body.model.strip())}

    @r.post("/models/remove")
    async def remove_model(body: ModelRef) -> dict[str, bool]:
        app.models.remove_model(body.id)
        return {"ok": True}

    @r.post("/models/test")
    async def test_model(body: ModelRef) -> dict[str, Any]:
        return await app.models.test(body.id)

    @r.post("/models/reset")
    async def reset_model(body: ModelRef) -> dict[str, bool]:
        """Forget a pause after errors or used-up quota, and try the model again."""
        model = app.settings.current.model(body.id)
        app.router.reset(body.id)
        if model:
            app.router.reset(f"provider:{model.provider}")
        return {"ok": True}

    @r.put("/models/roles")
    async def set_chain(body: Chain) -> dict[str, bool]:
        if body.role not in ROLES:
            raise ValueError(f"There is no role {body.role}.")
        if missing := [m for m in body.chain if app.settings.current.model(m) is None]:
            raise ValueError(f"{missing[0]} is not set up.")
        roles = {k: v.model_dump(mode="json") for k, v in app.settings.current.roles.items()}
        roles[body.role] = {"chain": body.chain}
        app.settings.update({"roles": roles})
        app.audit.log("settings", f"model order for {body.role} changed", actor="owner", target=", ".join(body.chain) or "automatic")
        return {"ok": True}

    @r.get("/ollama")
    async def ollama() -> dict[str, Any]:
        return {**await app.models.local_status(), "jobs": list(app.models.jobs.values())}

    @r.post("/ollama/pull")
    async def pull(body: Name) -> dict[str, str]:
        return {"job": app.models.pull(body.name.strip())}

    @r.post("/ollama/pull/{job_id}/cancel")
    async def cancel_pull(job_id: str) -> dict[str, bool]:
        app.models.cancel_pull(job_id)
        return {"ok": True}

    @r.post("/ollama/delete")
    async def delete_local(body: Name) -> dict[str, bool]:
        await app.models.delete_local(body.name)
        return {"ok": True}

    @r.post("/ollama/load")
    async def load_local(body: Name) -> dict[str, bool]:
        await app.models.load_local(body.name)
        return {"ok": True}

    @r.post("/ollama/unload")
    async def unload_local(body: Name) -> dict[str, bool]:
        await app.models.unload_local(body.name)
        return {"ok": True}

    @r.get("/usage")
    async def usage(days: int = 14) -> list[dict[str, Any]]:
        return db.query("SELECT * FROM usage_ledger WHERE day>=? ORDER BY day DESC, requests DESC LIMIT 1000", (time.strftime("%Y-%m-%d", time.gmtime(time.time() - min(days, 365) * 86400)),))

    # -- memory -------------------------------------------------------------------------------------------
    @r.get("/memories")
    async def memories(kind: str = "", query: str = "") -> dict[str, Any]:
        found = await app.memory.search(query, kinds=[kind] if kind else (), limit=60) if query.strip() else app.memory.list(kind, limit=500)
        return {"memories": [{k: v for k, v in m.items() if k != "embedding"} for m in found], "counts": app.memory.counts(), "folders": app.documents.folders(), "backups": backup.listing(app)}

    @r.post("/memories")
    async def add_memory(body: NewMemory) -> dict[str, Any]:
        extra = {} if body.sensitive is None else {"sensitive": body.sensitive}
        row = app.memory.add(body.kind, body.content, title=body.title, tags=body.tags, pinned=body.pinned, source="owner", **extra)
        return {k: v for k, v in row.items() if k != "embedding"}

    @r.patch("/memories/{memory_id}")
    async def edit_memory(memory_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in app.memory.update(memory_id, **patch).items() if k != "embedding"}

    @r.delete("/memories/{memory_id}")
    async def drop_memory(memory_id: str) -> dict[str, bool]:
        app.memory.delete(memory_id)
        return {"ok": True}

    @r.delete("/memories")
    async def clear_memories(kind: str) -> dict[str, int]:
        return {"deleted": app.memory.clear(kind)}

    @r.get("/memories/export")
    async def export_memories() -> Response:
        text = json.dumps(app.memory.export(), ensure_ascii=False, indent=2, default=str)
        return Response(text, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="jarvis-memory-{time.strftime("%Y%m%d")}.json"'})

    @r.post("/memories/import")
    async def import_memories(file: dict[str, Any]) -> dict[str, int]:
        return {"added": app.memory.import_(file)}

    @r.post("/documents")
    async def add_documents(body: Name) -> dict[str, Any]:
        return await app.documents.add_folder(body.name)

    @r.post("/documents/{folder_id}/index")
    async def index_documents(folder_id: str) -> dict[str, Any]:
        return await app.documents.index(folder_id)

    @r.delete("/documents/{folder_id}")
    async def drop_documents(folder_id: str) -> dict[str, bool]:
        app.documents.remove_folder(folder_id)
        return {"ok": True}

    @r.post("/backups")
    async def make_backup() -> dict[str, str]:
        return {"name": (await asyncio.to_thread(backup.create, app)).name}

    @r.get("/backups/{name}")
    async def get_backup(name: str) -> FileResponse:
        return FileResponse(_inside(app.paths.backups, name), filename=name)

    @r.post("/backups/{name}/restore")
    async def restore_backup(name: str) -> dict[str, bool]:
        app.orchestrator.cancel_all()
        await asyncio.to_thread(backup.restore, app, name)
        return {"ok": True}

    @r.delete("/backups/{name}")
    async def drop_backup(name: str) -> dict[str, bool]:
        _inside(app.paths.backups, name).unlink()
        return {"ok": True}

    # -- computer, logs, measurements ----------------------------------------------------------------------
    @r.get("/system")
    async def system() -> dict[str, Any]:
        def look() -> dict[str, Any]:
            rows = []
            for p in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent"]):
                info = p.info
                rows.append({"pid": info["pid"], "name": info["name"] or "?", "ram_mb": round((info["memory_info"].rss if info["memory_info"] else 0) / 1048576), "cpu": info["cpu_percent"] or 0})
            rows.sort(key=lambda x: (-x["cpu"], -x["ram_mb"]))
            return {"now": app.monitor.sample(), "processes": rows[:40]}

        return {"hardware": app.hardware, **await asyncio.to_thread(look), "children": app.processes.live, "active_calls": app.executor.active}

    @r.get("/metrics")
    async def metrics(hours: float = 24) -> dict[str, Any]:
        rows = app.metrics.summary(min(max(hours, 0.1), 24 * 30))
        providers = db.query("SELECT json_extract(labels,'$.provider') provider, count(*) n, avg(value) average FROM metrics WHERE name='llm.ttft_ms' AND ts>? GROUP BY provider", (time.time() - hours * 3600,))
        return {"metrics": rows, "first_token_by_provider": providers}

    @r.get("/metrics/{name}")
    async def series(name: str, hours: float = 24, limit: int = 300) -> list[dict[str, Any]]:
        return db.query("SELECT ts, value FROM metrics WHERE name=? AND ts>? ORDER BY ts DESC LIMIT ?", (name, time.time() - hours * 3600, min(limit, 2000)))[::-1]

    @r.get("/audit")
    async def audit(kind: str = "", status: str = "", text: str = "", before: int = 0, limit: int = 100) -> list[dict[str, Any]]:
        return app.audit.search(kind=kind, status=status, text=text, before=before or None, limit=limit)

    @r.get("/audit/verify")
    async def audit_verify() -> dict[str, Any]:
        return await asyncio.to_thread(app.audit.verify)

    @r.get("/actions")
    async def actions(limit: int = 100, status: str = "", tool: str = "") -> list[dict[str, Any]]:
        where, params = ["1"], []
        for column, value in (("status", status), ("tool", tool)):
            if value:
                where.append(f"{column}=?")
                params.append(value)
        return db.query(f"SELECT id, run_id, tool, actor, level, status, summary, target, error, started_at, duration_ms FROM tool_calls WHERE {' AND '.join(where)} ORDER BY started_at DESC LIMIT ?", (*params, min(limit, 500)))

    @r.get("/diagnostics")
    async def diagnostics() -> Response:
        """For a bug report: versions, settings and recent problems, without keys, names and folders."""
        text = json.dumps(await asyncio.to_thread(_diagnose, app), ensure_ascii=False, indent=2, default=str)
        return Response(text, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="jarvis-diagnostics-{time.strftime("%Y%m%d-%H%M")}.json"'})

    @r.get("/captures/{name}")
    async def capture(name: str) -> FileResponse:
        return FileResponse(_inside(app.paths.captures, name))

    @r.get("/desktop")
    async def desktop() -> dict[str, Any]:
        ok, why = app.desktop.available()
        windows: list[dict[str, Any]] = []
        if ok:
            try:
                found, front = await app.desktop.run(lambda: (app.desktop.windows(), app.desktop._b.foreground()))
                windows = [{"title": w.title, "app": w.app, "state": w.state, "active": bool(front and w.handle == front.handle), "elevated": w.elevated} for w in found]
            except (ToolError, TimeoutError) as exc:
                why = str(exc)
        shots = sorted(app.paths.captures.glob("*.png"), reverse=True)[:12]
        return {"available": ok, "reason": why, "windows": windows, "captures": [{"name": c.name, "at": c.stat().st_mtime} for c in shots], "browser": dict(zip(("available", "reason"), app.browser.available(), strict=True)), "tabs": await app.browser.tabs(), "hands_off": app.settings.current.desktop.hands_off}

    # -- coding ----------------------------------------------------------------------------------------------
    @r.get("/projects")
    async def projects() -> dict[str, Any]:
        return {"projects": app.projects.list(), "active": app.settings.current.active_project}

    @r.get("/projects/current")
    async def project() -> dict[str, Any]:
        current = app.projects.current()
        text, data = await app.projects.overview(current)
        return {"text": text, **data, "changes": app.changes.list(current["id"], 40), "tests": app.projects.test_runs(current["id"], 20)}

    @r.post("/projects/close")
    async def close_project() -> dict[str, bool]:
        app.projects.close()
        return {"ok": True}

    @r.delete("/projects/{project_id}")
    async def forget_project(project_id: str) -> dict[str, bool]:
        app.projects.forget(project_id)
        return {"ok": True}

    @r.get("/projects/current/files")
    async def project_files(folder: str = "") -> dict[str, Any]:
        current = app.projects.current()
        root = Path(current["path"])
        here = app.path_policy.check(folder, base=root) if folder else root

        def look() -> list[dict[str, Any]]:
            out = []
            for entry in os.scandir(here):
                if entry.name in (".git", "node_modules", "__pycache__", ".venv") or entry.is_symlink():
                    continue
                relative = Path(entry.path).relative_to(root).as_posix()
                out.append({"name": entry.name, "path": relative, "folder": entry.is_dir(), "size": 0 if entry.is_dir() else entry.stat().st_size, "protected": app.path_policy.is_sensitive(entry.path)})
            return sorted(out, key=lambda e: (not e["folder"], e["name"].lower()))[:1000]

        return {"folder": folder, "entries": await asyncio.to_thread(look)}

    @r.get("/projects/current/file")
    async def project_file(path: str) -> dict[str, Any]:
        from ..coding.index import language_of
        from ..tools.extract import extract_text

        root = Path(app.projects.current()["path"])
        file = app.path_policy.check(path, base=root)
        limit = app.settings.current.files.max_read_kb * 1024
        text = await asyncio.to_thread(extract_text, file, limit)
        return {"path": file.relative_to(root).as_posix(), "text": text.replace("\r\n", "\n"), "language": language_of(file.name), "size": file.stat().st_size, "cut": file.stat().st_size > limit}

    @r.get("/projects/current/diff")
    async def project_diff() -> dict[str, str]:
        from ..coding import git

        root = Path(app.projects.current()["path"])
        return {"diff": app.secrets.redact(await git.must(app, root, "diff", "--no-ext-diff", "--no-textconv", "HEAD", limit=1_000_000))}

    @r.get("/projects/current/log")
    async def project_log() -> dict[str, str]:
        from ..coding import git

        try:
            return {"log": app.secrets.redact(await git.history(app, Path(app.projects.current()["path"])))}
        except ToolError:
            return {"log": ""}  # a repository without commits

    @r.post("/changes/{change_id}/reject")
    async def reject_change(change_id: str) -> dict[str, Any]:
        return {"status": app.changes.reject(change_id)["status"]}

    @r.get("/tests/{run_id}")
    async def test_run(run_id: str) -> dict[str, Any]:
        row = db.one("SELECT * FROM test_runs WHERE id=?", (run_id,))
        if row is None:
            raise KeyError("There is no such test run.")
        return row

    # -- security, research, automation -------------------------------------------------------------------------
    @r.get("/security")
    async def security(project: str = "") -> dict[str, Any]:
        lab = app.security
        return {"counts": lab.counts(project or None), "scans": lab.scans(20), "scopes": lab.scopes(), "statement": STATEMENT, "active_testing": app.settings.current.security_lab.active_testing}

    @r.get("/security/findings")
    async def findings(project: str = "", status: str = "active", severity: str = "", category: str = "", limit: int = 300) -> list[dict[str, Any]]:
        return app.security.findings(project or None, status=status, severity=severity, category=category, limit=min(limit, 1000))

    @r.get("/security/scanners")
    async def scanners() -> list[dict[str, Any]]:
        return await app.security.engines.status()

    @r.get("/security/report")
    async def report(project: str = "") -> PlainTextResponse:
        return PlainTextResponse(app.security.report(project or None), media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="security-report-{time.strftime("%Y%m%d")}.md"'})

    @r.get("/research")
    async def research(query: str = "") -> dict[str, Any]:
        return {"engines": app.research.engines(), "chosen": app.settings.current.research.engine, "notes": app.research.notes(query)}

    @r.delete("/research/{note_id}")
    async def drop_note(note_id: str) -> dict[str, bool]:
        app.research.forget(note_id)
        return {"ok": True}

    @r.get("/workflows")
    async def workflows() -> dict[str, Any]:
        return {"workflows": app.automation.list(), "runs": app.automation.runs(limit=40), "running": list(app.automation.running)}

    @r.post("/workflows/check")
    async def check_workflow(body: dict[str, Any]) -> list[dict[str, Any]]:
        """What the steps of a draft mean, and which of them would ask, before it is saved."""
        return await app.automation.check(body.get("steps") or [])

    @r.post("/workflows/runs/{run_id}/cancel")
    async def cancel_workflow(run_id: str) -> dict[str, bool]:
        return {"ok": app.automation.cancel(run_id)}

    # -- voice --------------------------------------------------------------------------------------------------
    @r.get("/voice")
    async def voice() -> dict[str, Any]:
        def look() -> dict[str, Any]:
            return {"devices": app.voice.host.devices(), "voices": [{"id": v.id, "name": v.name, "language": v.language, "engine": v.engine} for v in app.voice.voices()]}

        return {"status": app.voice.status(), "models": app.voice.models.status(), **await asyncio.to_thread(look)}

    @r.post("/voice/talk")
    async def talk(body: Talk) -> dict[str, Any]:
        v = app.voice
        if body.action in ("down", "up"):
            v.talk(body.action == "down")
        elif body.action == "toggle":
            v.talk(True)
            v.talk(False)
        elif body.action == "cancel":
            v.cancel_listening()
        elif body.action == "quiet":
            v.quiet()
        else:
            v.set_muted(body.action == "mute")
        return v.status()

    @r.post("/voice/say")
    async def say(body: Text) -> dict[str, bool]:
        app.voice.say(body.text or "JARVIS is ready.")
        return {"ok": True}

    @r.post("/voice/download")
    async def download_voice(body: Speech) -> dict[str, str]:
        return {"job": app.voice.models.download(body.kind, body.item)}

    @r.post("/voice/download/{job_id}/cancel")
    async def cancel_voice_download(job_id: str) -> dict[str, bool]:
        app.voice.models.cancel(job_id)
        return {"ok": True}

    @r.post("/voice/remove")
    async def remove_voice(body: Speech) -> dict[str, bool]:
        done = app.voice.models.remove(body.kind, body.item)
        await app.voice.models_changed()
        return {"ok": done}

    @r.post("/upload")
    async def upload(file: UploadFile) -> Any:
        """A file dropped into the command area. It lands in the default folder, never over an existing file."""
        folder = app.path_policy.default_dir()
        if folder is None:
            return JSONResponse({"error": "Authorize a folder in Settings > Files first; the file is kept there."}, 400)
        name = "".join(c for c in Path(file.filename or "file").name if c not in '<>:"/\\|?*' and ord(c) > 31)[:120] or "file"
        target = app.path_policy.check(str(folder / name), "write")
        for n in range(2, 100):
            if not target.exists():
                break
            target = target.with_name(f"{Path(name).stem} ({n}){Path(name).suffix}")
        size = 0
        with target.open("xb") as out:
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > 100_000_000:
                    out.close()
                    target.unlink()
                    return JSONResponse({"error": "The file is larger than 100 MB."}, 413)
                out.write(chunk)
        app.audit.log("tool", f"received the file {target.name}", actor="owner", target=str(target), size=size)
        return {"path": str(target), "name": target.name, "size": size}

    return r


def _loads(text: str | None) -> Any:
    try:
        return json.loads(text or "{}")
    except ValueError:
        return {}


def _inside(folder: Path, name: str) -> Path:
    path = folder / Path(name).name
    if not path.is_file():
        raise KeyError("There is no such file.")
    return path


def _diagnose(app: Jarvis) -> dict[str, Any]:
    from importlib.metadata import PackageNotFoundError, version

    def installed(name: str) -> str:
        try:
            return version(name)
        except PackageNotFoundError:
            return "missing"

    home, user = str(Path.home()), Path.home().name
    values = app.settings.current.model_dump(mode="json")
    values["owner"] = {"language": values["owner"]["language"]}
    values["files"]["roots"] = [{"access": r["access"]} for r in values["files"]["roots"]]
    for provider in values["providers"]:
        provider["headers"] = sorted(provider["headers"])
    problems = [{k: e.get(k) for k in ("ts", "kind", "action", "status")} | {"error": (e.get("detail") or {}).get("error", "")} for e in app.audit.search(kind="error", limit=60)]
    raw = {
        "version": __version__, "python": sys.version, "system": platform.platform(), "hardware": {k: v for k, v in app.hardware.items() if k != "computer"}, "packages": {n: installed(n) for n in ("fastapi", "uvicorn", "httpx", "pydantic", "faster-whisper", "onnxruntime", "sounddevice", "piper-tts", "playwright", "semgrep", "yara-python", "comtypes")},
        "settings": values, "models": [{k: m[k] for k in ("id", "usable", "why", "locality")} for m in app.router.overview()], "voice": app.voice.status(), "metrics": app.metrics.summary(24), "problems": problems, "database_mb": round(app.paths.db.stat().st_size / 1048576, 1),
    }  # fmt: skip
    text = app.secrets.redact(json.dumps(raw, ensure_ascii=False, default=str))
    for private in (home, home.replace("\\", "\\\\")):
        text = text.replace(private, "~")
    if len(user) > 2:
        text = text.replace(user, "<user>")
    return json.loads(text)
