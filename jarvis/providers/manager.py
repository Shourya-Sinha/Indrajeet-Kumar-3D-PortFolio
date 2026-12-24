"""Add, test, download, update, replace and remove models and providers. No code changes needed."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import TYPE_CHECKING, Any

from ..config.paths import data_file
from ..config.settings import ModelConfig, ProviderConfig
from ..core.db import new_id
from .ollama import OllamaAdapter, has_cloud_tag
from .types import ChatRequest, Delta, Done, Message, ProviderError, Reset, ToolSpec

if TYPE_CHECKING:
    from ..runtime import Jarvis


class ModelManager:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self.jobs: dict[str, dict[str, Any]] = {}
        self._job_tasks: dict[str, asyncio.Task] = {}

    @staticmethod
    def catalog() -> dict[str, Any]:
        return json.loads(data_file("providers.json").read_text(encoding="utf-8"))

    def _preset(self, name: str | None) -> dict[str, Any]:
        return next((p for p in self.catalog()["presets"] if p["preset"] == name), {})

    # -- providers ----------------------------------------------------------------------------
    def providers(self) -> list[dict[str, Any]]:
        app = self._app
        out = []
        for p in app.settings.current.providers:
            preset = self._preset(p.preset)
            health = app.router.health(f"provider:{p.id}")
            out.append({
                **p.model_dump(mode="json"), "has_key": app.secrets.has(f"provider:{p.id}"), "health": health.status, "health_message": health.message,
                "models": sum(m.provider == p.id for m in app.settings.current.models), "free_note": preset.get("free_note", ""),
                "limits_url": preset.get("limits_url", ""), "key_url": preset.get("key_url", ""),
            })  # fmt: skip
        return out

    def add_provider(self, preset_name: str, *, key: str = "", name: str = "", base_url: str = "", provider_id: str = "", with_suggested: bool = True) -> str:
        """Add a provider from a preset, with the models the preset suggests as a starting point."""
        app = self._app
        preset = self._preset(preset_name)
        if not preset:
            raise ValueError(f"unknown provider preset '{preset_name}'")
        if preset.get("custom") and not base_url:
            raise ValueError("enter the address of the API")
        s = app.settings.current
        wanted = provider_id or re.sub(r"[^a-z0-9]+", "-", (name or preset["name"]).lower()).strip("-")[:36] or preset_name
        pid, n = wanted, 2
        while s.provider(pid):
            pid, n = f"{wanted}-{n}", n + 1
        config = ProviderConfig(
            id=pid, name=name or preset["name"], kind=preset["kind"], base_url=base_url or preset["base_url"], locality=preset.get("locality", "cloud"),
            tier=preset["tier"], priority=preset["priority"], needs_key=preset.get("needs_key", True), preset=preset_name, quota_reset=preset.get("quota_reset", "utc"),
            quota_path=preset.get("quota_path", ""),
        )  # fmt: skip
        if config.needs_key and not key and not app.secrets.has(f"provider:{pid}"):
            raise ValueError(f"{config.name} needs an API key")
        models = [m.model_dump(mode="json") for m in s.models]
        for suggestion in preset.get("suggested", []) if with_suggested else []:
            models.append(ModelConfig(id=f"{pid}/{suggestion['model']}", provider=pid, **suggestion).model_dump(mode="json"))
        if key:
            app.secrets.set(f"provider:{pid}", key)
        app.settings.update({"providers": [*[p.model_dump(mode="json") for p in s.providers], config.model_dump(mode="json")], "models": models})
        app.audit.log("settings", f"added provider {config.name}", actor="owner", target=config.base_url)
        return pid

    def update_provider(self, provider_id: str, patch: dict[str, Any]) -> None:
        app = self._app
        key = patch.pop("key", None)
        self._patch("providers", provider_id, patch)
        if key:
            app.secrets.set(f"provider:{provider_id}", key)
        app.router.forget(provider_id)
        app.audit.log("settings", "updated provider", actor="owner", target=provider_id, fields=sorted([*patch, *(["key"] if key else [])]))

    def remove_provider(self, provider_id: str) -> None:
        app, s = self._app, self._app.settings.current
        if not s.provider(provider_id):
            raise KeyError(f"no provider '{provider_id}'")
        app.settings.update({
            "providers": [p.model_dump(mode="json") for p in s.providers if p.id != provider_id],
            "models": [m.model_dump(mode="json") for m in s.models if m.provider != provider_id],
        })  # fmt: skip
        app.secrets.delete(f"provider:{provider_id}")
        app.router.forget(provider_id)
        app.audit.log("settings", "removed provider", actor="owner", target=provider_id)

    # -- models -------------------------------------------------------------------------------
    def _patch(self, section: str, item_id: str, patch: dict[str, Any]) -> None:
        items = [i.model_dump(mode="json") for i in getattr(self._app.settings.current, section)]
        item = next((i for i in items if i["id"] == item_id), None)
        if item is None:
            raise KeyError(f"no {section[:-1]} '{item_id}'")
        unknown = set(patch) - set(item) | {"id"} & set(patch)
        if unknown:
            raise ValueError(f"cannot set {', '.join(sorted(unknown))}")
        item.update(patch)
        self._app.settings.update({section: items})

    def add_model(self, provider_id: str, model: str, **fields: Any) -> str:
        s = self._app.settings.current
        provider = s.provider(provider_id)
        if provider is None:
            raise KeyError(f"no provider '{provider_id}'")
        model_id = f"{provider_id}/{model}"
        if s.model(model_id):
            raise ValueError(f"{model} is already set up")
        config = ModelConfig(id=model_id, provider=provider_id, model=model, **{"priority": provider.priority, **fields})
        self._app.settings.update({"models": [*[m.model_dump(mode="json") for m in s.models], config.model_dump(mode="json")]})
        self._app.audit.log("settings", "added model", actor="owner", target=model_id)
        return model_id

    def update_model(self, model_id: str, patch: dict[str, Any]) -> None:
        self._patch("models", model_id, patch)
        self._app.router.reset(model_id)
        self._app.audit.log("settings", "updated model", actor="owner", target=model_id, fields=sorted(patch))

    def replace_model(self, model_id: str, new_model: str) -> str:
        """Swap the model behind a configuration. Roles, limits and position in the chain stay."""
        s = self._app.settings.current
        old = s.model(model_id)
        if old is None:
            raise KeyError(f"no model '{model_id}'")
        new_id_ = f"{old.provider}/{new_model}"
        if new_id_ != model_id and s.model(new_id_):
            raise ValueError(f"{new_model} is already set up")
        models = [m.model_dump(mode="json") for m in s.models]
        for m in models:
            if m["id"] == model_id:
                m.update(id=new_id_, model=new_model, label="")
        roles = {r: {"chain": [new_id_ if i == model_id else i for i in c.chain]} for r, c in s.roles.items()}
        manual = new_id_ if s.routing.manual_model == model_id else s.routing.manual_model
        self._app.settings.update({"models": models, "roles": roles, "routing": {"manual_model": manual}})
        self._app.router.reset(model_id)
        self._app.audit.log("settings", "replaced model", actor="owner", target=new_id_, previous=model_id)
        return new_id_

    def remove_model(self, model_id: str) -> None:
        s = self._app.settings.current
        if not s.model(model_id):
            raise KeyError(f"no model '{model_id}'")
        roles = {r: {"chain": [i for i in c.chain if i != model_id]} for r, c in s.roles.items()}
        manual = None if s.routing.manual_model == model_id else s.routing.manual_model
        self._app.settings.update({"models": [m.model_dump(mode="json") for m in s.models if m.id != model_id], "roles": roles, "routing": {"manual_model": manual}})
        self._app.router.reset(model_id)
        self._app.audit.log("settings", "removed model", actor="owner", target=model_id)

    async def remote_models(self, provider_id: str) -> list[dict[str, Any]]:
        """The provider's own current model list."""
        provider = self._app.settings.current.provider(provider_id)
        if provider is None:
            raise KeyError(f"no provider '{provider_id}'")
        models = await self._app.router.adapter(provider).list_models()
        suffix = self._preset(provider.preset).get("model_filter", "")
        known = {m.model for m in self._app.settings.current.models if m.provider == provider_id}
        rows = [
            {"id": m.id, "label": m.label, "context": m.context, "max_output": m.max_output, "tools": m.tools, "vision": m.vision, "size_bytes": m.size_bytes, "free": m.free or bool(suffix and m.id.endswith(suffix)), "added": m.id in known, "detail": m.detail}
            for m in models
        ]
        return sorted(rows, key=lambda r: (not r["free"], r["id"]))

    async def test(self, model_id: str) -> dict[str, Any]:
        """One small real request: text, then a tool call when the model is set up for tools."""
        app = self._app
        model = app.settings.current.model(model_id)
        provider = app.settings.current.provider(model.provider) if model else None
        if model is None or provider is None:
            raise KeyError(f"no model '{model_id}'")
        if "embedding" in model.roles and len(model.roles) == 1:
            started = time.perf_counter()
            try:
                vectors = await app.router.adapter(provider).embed(model, ["JARVIS"])
            except ProviderError as exc:
                return {"ok": False, "error": exc.message, "error_kind": exc.kind}
            return {"ok": True, "reply": f"{len(vectors[0])} dimensions", "ttft_ms": round((time.perf_counter() - started) * 1000), "tools": None}
        app.router.reset(model_id)
        if app.router.health(f"provider:{provider.id}").status != "ok":
            app.router.reset(f"provider:{provider.id}")
        who = app.owner()
        tools = [ToolSpec("get_code", "Returns the code word", {"type": "object", "properties": {}})] if model.tools != "none" else []
        ask = "Call the tool get_code now." if tools else "Reply with the single word: ready"
        result: dict[str, Any] = {"ok": False, "reply": "", "tools": None}
        started = time.perf_counter()
        try:
            async for event in app.router._attempt(provider, model, ChatRequest([Message("user", ask)], tools, max_output=max(256, min(model.max_output, 1024))), who, 0):
                if isinstance(event, Done):
                    result.update(ok=True, tokens_in=event.usage.tokens_in, tokens_out=event.usage.tokens_out, load_ms=event.usage.load_ms, tokens_per_s=event.usage.tokens_per_s)
                elif isinstance(event, Delta):
                    result["reply"] += event.text
                elif type(event).__name__ == "Call":
                    result["tools"] = True
                if "ttft_ms" not in result and not isinstance(event, Done | Reset):
                    result["ttft_ms"] = round((time.perf_counter() - started) * 1000)
        except ProviderError as exc:
            app.router._mark(provider, model, exc)
            result.update(error=exc.message, error_kind=exc.kind)
        if tools and result["ok"] and not result["tools"]:
            result["tools"] = False
        result["total_ms"] = round((time.perf_counter() - started) * 1000)
        app.audit.log("model", "tested model", actor="owner", target=model_id, status="ok" if result["ok"] else "failed", duration_ms=result["total_ms"], error=result.get("error", ""))
        return result

    async def check_provider(self, provider_id: str) -> dict[str, Any]:
        """Checks address and key without spending a generation request."""
        app = self._app
        provider = app.settings.current.provider(provider_id)
        if provider is None:
            raise KeyError(f"no provider '{provider_id}'")
        adapter = app.router.adapter(provider)
        started = time.perf_counter()
        try:
            models = await adapter.list_models()
            quota = await adapter.official_quota()
            if quota:
                app.router._store_official(provider_id, quota)
        except ProviderError as exc:
            return {"ok": False, "error": exc.message, "error_kind": exc.kind}
        app.router.reset(f"provider:{provider_id}")
        return {"ok": True, "models": len(models), "latency_ms": round((time.perf_counter() - started) * 1000), "quota": quota}

    # -- local models -------------------------------------------------------------------------
    def _ollama(self, provider_id: str = "") -> tuple[ProviderConfig, OllamaAdapter]:
        provider = next((p for p in self._app.settings.current.providers if p.kind == "ollama" and (not provider_id or p.id == provider_id)), None)
        if provider is None:
            raise KeyError("Ollama is not set up as a provider")
        return provider, self._app.router.adapter(provider)  # type: ignore[return-value]

    async def local_status(self) -> dict[str, Any]:
        try:
            provider, adapter = self._ollama()
        except KeyError:
            return {"configured": False, "running": False, "models": [], "loaded": []}
        try:
            version = await adapter.version()
            models, loaded = await asyncio.gather(adapter.list_models(), adapter.loaded())
        except ProviderError as exc:
            return {"configured": True, "running": False, "error": exc.message, "provider": provider.id, "models": [], "loaded": []}
        known = {m.model for m in self._app.settings.current.models if m.provider == provider.id}
        return {
            "configured": True, "running": True, "version": version, "provider": provider.id, "loaded": loaded,
            "models": [{"name": m.id, "size": m.size_bytes, "added": m.id in known or m.id.removesuffix(":latest") in known, **m.detail, "cloud": bool(m.detail.get("remote_host")) or has_cloud_tag(m.id)} for m in models],
        }  # fmt: skip

    def pull(self, name: str) -> str:
        """Download or update a local model in the background, with progress events."""
        if not re.fullmatch(r"[A-Za-z0-9][\w./:-]{0,120}", name):
            raise ValueError("that is not a valid model name")
        if any(j["name"] == name and j["status"] == "running" for j in self.jobs.values()):
            raise ValueError(f"{name} is already downloading")
        provider, _ = self._ollama()
        job_id = new_id("pull")
        self.jobs[job_id] = {"id": job_id, "name": name, "status": "running", "message": "starting", "completed": 0, "total": 0, "started_at": time.time()}
        self._job_tasks[job_id] = self._app.spawn(self._pull(job_id, provider, name), f"download {name}")
        return job_id

    async def _pull(self, job_id: str, provider: ProviderConfig, name: str) -> None:
        app, job = self._app, self.jobs[job_id]
        adapter: OllamaAdapter = app.router.adapter(provider)  # type: ignore[assignment]
        layers: dict[str, tuple[int, int]] = {}
        last = 0.0
        try:
            async for chunk in adapter.pull(name):
                if chunk.get("digest") and chunk.get("total"):
                    layers[chunk["digest"]] = (chunk.get("completed") or 0, chunk["total"])
                job.update(message=chunk.get("status", ""), completed=sum(c for c, _ in layers.values()), total=sum(t for _, t in layers.values()))
                if time.monotonic() - last > 0.3:
                    last = time.monotonic()
                    app.bus.publish("model.download", **job)
            await self._register_local(provider, adapter, name)
            job.update(status="done", message="ready")
        except ProviderError as exc:
            job.update(status="failed", message=exc.message)
        except asyncio.CancelledError:
            job.update(status="cancelled", message="stopped; run it again to continue where it left off")
        finally:
            app.audit.log("model", "model download", actor="owner", target=name, status=job["status"], message=job["message"])
            app.bus.publish("model.download", **job)
            self._job_tasks.pop(job_id, None)

    async def _register_local(self, provider: ProviderConfig, adapter: OllamaAdapter, name: str) -> None:
        """Set the new model up from what Ollama itself reports about it."""
        app = self._app
        if app.settings.current.model(f"{provider.id}/{name}"):
            app.router.reset(f"{provider.id}/{name}")
            return
        info = await adapter.show(name)
        caps = set(info["capabilities"])
        if "embedding" in caps:
            fields: dict[str, Any] = {"roles": ["embedding"], "tools": "none"}
        else:
            fields = {"roles": ["chat"], "tools": "native" if "tools" in caps else "json", "vision": "vision" in caps, "thinking": "off" if "thinking" in caps else "auto", "timeout_s": 180}
            if "vision" in caps:
                fields["roles"].append("vision")
            fields["context_budget"] = min(8192, info["context"] or 8192)
        runs_here = not any(m.detail.get("remote_host") for m in await adapter.list_models() if m.id.removesuffix(":latest") == name.removesuffix(":latest")) and not has_cloud_tag(name)
        self.add_model(provider.id, name, label=f"{name} ({'local' if runs_here else 'Ollama cloud'})", **fields)

    def cancel_pull(self, job_id: str) -> None:
        if task := self._job_tasks.get(job_id):
            task.cancel()

    async def delete_local(self, name: str) -> None:
        provider, adapter = self._ollama()
        try:
            await adapter.unload(name)  # Ollama's delete does not free the memory by itself
        except ProviderError:
            pass
        await adapter.delete(name)
        if self._app.settings.current.model(f"{provider.id}/{name}"):
            self.remove_model(f"{provider.id}/{name}")
        self._app.audit.log("model", "deleted local model", actor="owner", target=name)

    async def load_local(self, model_id: str) -> None:
        model = self._app.settings.current.model(model_id)
        if model is None:
            raise KeyError(f"no model '{model_id}'")
        provider, adapter = self._ollama(model.provider)
        with self._app.metrics.timer("llm.load_ms", model=model_id):
            async with self._app.router._slot(provider, model):
                await adapter.load(model)

    async def unload_local(self, name: str) -> None:
        await self._ollama()[1].unload(name)
