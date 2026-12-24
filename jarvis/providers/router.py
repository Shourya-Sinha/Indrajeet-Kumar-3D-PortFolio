"""Chooses a model for each request and moves on when one cannot answer.

Rules the owner can rely on:
- One failed request is never treated as an exhausted quota. Only explicit evidence is.
- Retries are bounded and back off exponentially.
- Private data goes to a cloud provider only when the owner's setting or approval allows it.
- Every answer names the provider and model that wrote it.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

import httpx
import psutil

from ..config.settings import ModelConfig, ProviderConfig
from ..core.db import dumps
from ..security.levels import EGRESS, Assessment, Level
from ..security.permissions import Requester, digest_of
from ..security.urls import is_local_address
from . import jsontools
from .anthropic import AnthropicAdapter
from .base import Adapter
from .gemini import GeminiAdapter
from .ollama import OllamaAdapter, has_cloud_tag
from .openai import OpenAIAdapter
from .types import (
    RETRYABLE,
    ChatRequest,
    Delta,
    Done,
    ProviderError,
    Reset,
    Stream,
    Usage,
    Using,
    estimate_tokens,
    fit_messages,
    message_tokens,
)

if TYPE_CHECKING:
    from ..runtime import Jarvis

log = logging.getLogger("jarvis.models")
ADAPTERS: dict[str, type[Adapter]] = {"openai": OpenAIAdapter, "anthropic": AnthropicAdapter, "gemini": GeminiAdapter, "ollama": OllamaAdapter}
ZONES = {"utc": ZoneInfo("UTC"), "pacific": ZoneInfo("America/Los_Angeles")}


class AllModelsFailed(Exception):
    """No model could answer. Carries what was tried so the message can be specific."""

    def __init__(self, attempts: list[dict[str, str]], message: str = "") -> None:
        self.attempts = attempts
        if not message:
            if attempts:
                message = "No model could answer. " + " ".join(f"{a['label']}: {a['reason']}" for a in attempts)
            else:
                message = "No model is set up for this. Add a provider or install a local model on the AI Models page."
        super().__init__(message)


@dataclass(slots=True)
class Health:
    status: str = "unknown"  # ok, cooling, quota, credit, auth, missing, offline, failing, unknown
    until: float | None = None  # None with a blocking status means "until the owner changes something"
    message: str = ""
    failures: int = 0
    last_ok: float | None = None
    last_error: float | None = None
    latency_ms: float | None = None

    def blocked(self) -> bool:
        if self.status in ("ok", "unknown"):
            return False
        return self.until is None or self.until > time.time()


_NOT_HERE = "This model is not downloaded yet. Get it on the page AI Models, under On this computer."
_UNTIL_CHANGED = {"auth": "auth", "permission": "auth", "model": "missing"}


def day_key(provider: ProviderConfig, at: float | None = None) -> str:
    zone = ZONES.get(provider.quota_reset)
    return datetime.fromtimestamp(at or time.time(), zone).strftime("%Y-%m-%d")


def next_reset(provider: ProviderConfig) -> float:
    zone = ZONES.get(provider.quota_reset)
    current = datetime.now(zone)
    midnight = (current + timedelta(days=1)).replace(hour=0, minute=1, second=0, microsecond=0)
    return midnight.timestamp()


class ModelRouter:
    def __init__(self, app: Jarvis, client: httpx.AsyncClient | None = None) -> None:
        self._app = app
        self.client = client or httpx.AsyncClient(limits=httpx.Limits(max_connections=20, max_keepalive_connections=8), follow_redirects=False)
        self._adapters: dict[str, Adapter] = {}
        self._health: dict[str, Health] = {}
        self._official: dict[str, dict[str, Any]] = {}
        self._local = asyncio.Lock()  # one local model at a time
        self._cloud = asyncio.Semaphore(4)
        self._sizes: dict[str, int] = {}
        self._remote: dict[str, tuple[float, set[str], set[str]]] = {}  # Ollama provider -> (checked at, installed, run elsewhere)
        self._looked = -1000.0
        for row in app.db.query("SELECT key, data FROM model_state"):
            import json

            kind, _, key = row["key"].partition("|")
            if kind == "health":
                self._health[key] = Health(**json.loads(row["data"]))
            elif kind == "official":
                self._official[key] = json.loads(row["data"])
        app.settings.on_change(self._on_settings)

    # -- configuration ------------------------------------------------------------------------
    def _on_settings(self, _settings: Any, changed: set[str]) -> None:
        if changed & {"providers", "models"}:
            self._adapters.clear()
            self._remote.clear()

    def forget(self, provider_id: str) -> None:
        """After a key or address change, earlier failures no longer count."""
        self._adapters.pop(provider_id, None)
        for key in [k for k in self._health if k == f"provider:{provider_id}" or self._provider_of(k) == provider_id]:
            self.reset(key)

    def _provider_of(self, key: str) -> str | None:
        model = self._app.settings.current.model(key)
        return model.provider if model else None

    def reset(self, key: str) -> None:
        self._health.pop(key, None)
        self._app.db.execute("DELETE FROM model_state WHERE key=?", (f"health|{key}",))

    def adapter(self, provider: ProviderConfig) -> Adapter:
        adapter = self._adapters.get(provider.id)
        if adapter is None:
            key = self._app.secrets.get(f"provider:{provider.id}")
            adapter = ADAPTERS[provider.kind](provider, key, self.client)
            adapter.on_quota = lambda info, pid=provider.id: self._store_official(pid, info)
            self._adapters[provider.id] = adapter
        if isinstance(adapter, OllamaAdapter):
            adapter.keep_alive = self._app.settings.current.performance.ollama_keep_alive
        return adapter

    def _store_official(self, provider_id: str, info: dict[str, Any]) -> None:
        key = f"{provider_id}/{info['model']}" if info.get("model") else provider_id
        self._official[key] = {**info, "at": time.time()}
        self._save("official", key, self._official[key])

    def _save(self, kind: str, key: str, value: dict[str, Any]) -> None:
        self._app.db.execute(
            "INSERT INTO model_state(key,data,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
            (f"{kind}|{key}", dumps(value), time.time()),
        )

    # -- health and quota ---------------------------------------------------------------------
    def health(self, key: str) -> Health:
        return self._health.get(key, Health())

    def _set_health(self, key: str, health: Health) -> None:
        self._health[key] = health
        self._save("health", key, asdict(health))
        self._app.bus.publish("model.health", key=key, **asdict(health))

    def _mark(self, provider: ProviderConfig, model: ModelConfig, exc: ProviderError) -> None:
        routing = self._app.settings.current.routing
        key = f"provider:{provider.id}" if exc.scope == "provider" else model.id
        old = self.health(key)
        fresh = Health(message=exc.message, failures=old.failures + 1, last_ok=old.last_ok, last_error=time.time(), latency_ms=old.latency_ms)
        now = time.time()
        if exc.kind == "quota":
            fresh.status, fresh.until = "quota", now + exc.retry_after if exc.retry_after else next_reset(provider)
        elif exc.kind == "credit":
            fresh.status, fresh.until = "credit", now + 6 * 3600
        elif exc.kind in _UNTIL_CHANGED:
            fresh.status, fresh.until = _UNTIL_CHANGED[exc.kind], None
        elif exc.kind == "rate_limit":
            fresh.status, fresh.until = "cooling", now + (exc.retry_after or 30)
        elif exc.kind in ("network", "timeout", "server"):
            tripped = fresh.failures >= routing.breaker_threshold
            local = provider.locality == "local"
            # A local server that is off answers "refused" at once, so there is no need to wait before asking again.
            fresh.status = "offline" if exc.kind == "network" else "failing" if tripped else "unknown"
            fresh.until = now + routing.breaker_cooldown_s if tripped and not local else now
        else:
            return  # the request was at fault, not the model
        if not routing.auto_recover and fresh.status in ("quota", "credit", "cooling"):
            fresh.until = None
        self._set_health(key, fresh)

    def _mark_ok(self, provider: ProviderConfig, model: ModelConfig, latency_ms: float) -> None:
        self._set_health(model.id, Health("ok", None, "", 0, time.time(), self.health(model.id).last_error, round(latency_ms)))
        if self.health(f"provider:{provider.id}").status not in ("ok", "unknown"):
            self._set_health(f"provider:{provider.id}", Health("ok", last_ok=time.time()))

    def _count(self, provider: ProviderConfig, model: ModelConfig, usage: Usage | None = None, *, request: bool = False, error: bool = False) -> None:
        self._app.db.execute(
            """INSERT INTO usage_ledger(day,provider,model,requests,tokens_in,tokens_out,errors) VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(day,provider,model) DO UPDATE SET requests=requests+excluded.requests, tokens_in=tokens_in+excluded.tokens_in,
               tokens_out=tokens_out+excluded.tokens_out, errors=errors+excluded.errors""",
            (day_key(provider), provider.id, model.id, int(request), usage.tokens_in if usage else 0, usage.tokens_out if usage else 0, int(error)),
        )

    def usage_today(self, provider: ProviderConfig, model: ModelConfig | None = None) -> dict[str, int]:
        sql = "SELECT COALESCE(SUM(requests),0) requests, COALESCE(SUM(tokens_in+tokens_out),0) tokens, COALESCE(SUM(errors),0) errors FROM usage_ledger WHERE day=? AND provider=?"
        params: list[Any] = [day_key(provider), provider.id]
        if model:
            sql, params = sql + " AND model=?", [*params, model.id]
        return self._app.db.one(sql, params) or {"requests": 0, "tokens": 0, "errors": 0}

    def _own_limit(self, provider: ProviderConfig, model: ModelConfig) -> str:
        """The owner's own daily limits. They stop a request before it costs anything."""
        for item, used in ((model, self.usage_today(provider, model)), (provider, self.usage_today(provider))):
            if item.daily_request_limit and used["requests"] >= item.daily_request_limit:
                return f"the daily limit of {item.daily_request_limit} requests you set is used up"
            if item.daily_token_limit and used["tokens"] >= item.daily_token_limit:
                return f"the daily limit of {item.daily_token_limit} tokens you set is used up"
        return ""

    def why_unavailable(self, provider: ProviderConfig | None, model: ModelConfig) -> str:
        """Empty when the model can be tried now."""
        if provider is None:
            return "its provider was removed"
        if not provider.enabled or not model.enabled:
            return "turned off"
        if provider.needs_key and not self._app.secrets.has(f"provider:{provider.id}"):
            return "no API key saved"
        for key in (f"provider:{provider.id}", model.id):
            health = self.health(key)
            if health.blocked():
                wait = f" Next try {_clock(health.until)}." if health.until else ""
                return f"{health.message}{wait}"
        return self._own_limit(provider, model)

    # -- where a model runs -------------------------------------------------------------------
    def locality(self, provider: ProviderConfig, model: ModelConfig) -> str:
        """"local" only when the model itself runs here. Reaching it through localhost is not enough:
        Ollama also relays to its own servers, and a public address is never local."""
        if provider.locality != "local" or not is_local_address(provider.base_url):
            return "cloud"
        if provider.kind == "ollama":
            elsewhere = self._remote.get(provider.id, (0.0, set(), set()))[2]
            if has_cloud_tag(model.model) or model.model in elsewhere:
                return "cloud"
        return "local"

    async def _confirm_local(self, provider: ProviderConfig, model: ModelConfig) -> bool:
        """Ask Ollama itself before private data is sent. A renamed cloud model has no telling name."""
        if self.locality(provider, model) != "local":
            return False
        if provider.kind != "ollama":
            return True
        checked, installed, _ = self._remote.get(provider.id, (0.0, set(), set()))
        if (time.monotonic() - checked > 60 or not checked or model.model not in installed) and model.model not in await self._installed(provider):
            raise ProviderError("model", _NOT_HERE, status=404)
        return self.locality(provider, model) == "local"

    async def _installed(self, provider: ProviderConfig) -> set[str]:
        """The models Ollama has now. Also notes which of them run on its own servers."""
        models = await self.adapter(provider).list_models()
        names = {n for m in models for n in (m.id, m.id.removesuffix(":latest"))}
        elsewhere = {n for m in models if m.detail.get("remote_host") for n in (m.id, m.id.removesuffix(":latest"))}
        self._remote[provider.id] = (time.monotonic(), names, elsewhere)
        return names

    async def look_at_local(self, max_age: float = 15) -> None:
        """Are the models on this computer really there? Asking costs nothing, so nobody has to guess. It also notices
        by itself when the owner has started Ollama or downloaded a model in the terminal."""
        if time.monotonic() - self._looked < max_age:
            return
        self._looked = time.monotonic()
        s = self._app.settings.current
        for provider in s.providers:
            mine = [m for m in s.models if m.provider == provider.id and m.enabled]
            if provider.kind != "ollama" or not provider.enabled or provider.locality != "local" or not is_local_address(provider.base_url) or not mine:
                continue
            try:
                names, off = await self._installed(provider), ""
            except ProviderError as exc:
                names, off = set(), exc.message
                self._remote.pop(provider.id, None)
            for model in mine:
                old = self.health(model.id)
                if off:
                    fresh = replace(old, status="offline", until=time.time(), message=off)
                elif model.model not in names:
                    fresh = replace(old, status="missing", until=None, message=_NOT_HERE)
                else:
                    fresh = Health(last_ok=old.last_ok, last_error=old.last_error) if old.status in ("missing", "offline") else old
                if (fresh.status, fresh.message) != (old.status, old.message):
                    self._set_health(model.id, fresh)

    def state(self, provider: ProviderConfig | None, model: ModelConfig) -> tuple[str, str]:
        """(ready, untried, unavailable or off) and why, for the owner to see. The router itself tries more than that."""
        if why := self.why_unavailable(provider, model):
            return ("off" if why == "turned off" else "unavailable"), why
        assert provider is not None
        for key in (f"provider:{provider.id}", model.id):
            if (health := self.health(key)).status in ("offline", "failing"):
                return "unavailable", health.message
        if self.health(model.id).status == "ok" or (provider.kind == "ollama" and model.model in self._remote.get(provider.id, (0.0, set(), set()))[1]):
            return "ready", ""
        return "untried", "Not used yet"

    # -- chain --------------------------------------------------------------------------------
    def chain(self, role: str, *, vision: bool = False, tools: bool = False, local_only: bool = False) -> list[tuple[ProviderConfig, ModelConfig]]:
        s = self._app.settings.current
        if s.routing.mode == "manual" and s.routing.manual_model and role not in ("embedding", "router"):
            chosen = [m for m in s.models if m.id == s.routing.manual_model]
        else:
            configured = s.roles[role].chain if role in s.roles else []
            chosen = [m for mid in configured if (m := s.model(mid))]
            if not chosen:
                chosen = [m for m in s.models if role in m.roles] or ([m for m in s.models if "chat" in m.roles] if role != "embedding" else [])
                providers = {p.id: p for p in s.providers}
                chosen.sort(key=lambda m: (self.locality(p, m) == "local" if (p := providers.get(m.provider)) else True, m.priority, p.priority if p else 0))
        out = []
        for model in chosen:
            provider = s.provider(model.provider)
            if provider is None or not model.enabled or not provider.enabled:
                continue
            if (s.routing.local_only or local_only) and self.locality(provider, model) != "local":
                continue
            if (vision and not model.vision) or (tools and model.tools == "none"):
                continue
            out.append((provider, model))
        return out

    # -- privacy ------------------------------------------------------------------------------
    async def _may_share(self, provider: ProviderConfig, model: ModelConfig, req: ChatRequest, who: Requester, memory: dict[str, Any]) -> bool:
        labels = sorted({m.private for m in req.messages if m.private})
        if not labels or await self._confirm_local(provider, model):
            return True
        policy = self._app.settings.current.routing.private_data_to_cloud
        if policy != "ask":
            return policy == "allow"
        permissions = self._app.permissions
        if permissions.has_grant("cloud_share", f"share:{provider.id}", who.run_id):
            return True
        refused: set[str] = memory.setdefault("cloud_refused", set())
        if provider.id in refused:
            return False
        shared: set[str] = memory.setdefault(f"cloud_ok:{provider.id}", set())
        new = [label for label in labels if label not in shared]
        if not new:
            return True
        size = sum(len(m.text) for m in req.messages if m.private)
        what = ", ".join(new[:4]) + (f" and {len(new) - 4} more" if len(new) > 4 else "")
        name = f"{provider.name}'s cloud servers" if provider.locality == "local" else provider.name
        assessment = Assessment(
            Level.ELEVATED, f"Send {what} to {name}", f"{provider.name} ({provider.base_url})", f"share:{provider.id}", frozenset({EGRESS}),
            detail={"what": new, "characters": size, "provider": provider.name, "note": "If you decline, JARVIS continues with a local model when one is available."},
        )  # fmt: skip
        approved, _ = await permissions.request("cloud_share", "", assessment, who, "private data would leave this computer", digest_of("cloud_share", {"p": provider.id, "l": new}))
        (shared.update(new) if approved else refused.add(provider.id))
        return approved

    # -- streaming ----------------------------------------------------------------------------
    async def stream(self, req: ChatRequest, role: str, who: Requester, memory: dict[str, Any] | None = None) -> Stream:
        """Yields one answer. A provider failure is invisible apart from a Reset and a Using event.

        `memory` belongs to one task and holds the owner's answers about sharing data. Background work
        sets `local_only` in it, because it must never interrupt the owner with a question.
        """
        app = self._app
        routing = app.settings.current.routing
        memory = memory if memory is not None else {}
        vision = any(m.images for m in req.messages)
        local_only = routing.local_only or bool(memory.get("local_only"))
        chain = self.chain(role, vision=vision, tools=bool(req.tools), local_only=local_only)
        attempts: list[dict[str, str]] = []
        if not chain and vision:
            raise AllModelsFailed([], "No model that can see images is set up. Turn on 'Vision' for a model that supports it on the AI Models page.")
        previous, failed_at = "", 0.0
        for provider, model in chain:
            label = model.label or model.id
            if self.health(model.id).status == "missing" and provider.kind == "ollama":
                await self.look_at_local(max_age=3)  # it may have arrived since
            if why := self.why_unavailable(provider, model):
                attempts.append({"id": model.id, "label": label, "reason": why})
                previous = previous or label
                continue
            try:
                if local_only and not await self._confirm_local(provider, model):
                    attempts.append({"id": model.id, "label": label, "reason": "it runs on Ollama's servers, and only local models are allowed."})
                    continue
                if not await self._may_share(provider, model, req, who, memory):
                    attempts.append({"id": model.id, "label": label, "reason": "you kept this data on this computer."})
                    continue
            except ProviderError as exc:  # the local server could not even be asked where the model runs
                self._mark(provider, model, exc)
                attempts.append({"id": model.id, "label": label, "reason": exc.message})
                previous = label
                continue
            if failed_at:
                app.metrics.record("llm.switch_ms", (time.perf_counter() - failed_at) * 1000, to=model.id)
            reason = attempts[-1]["reason"] if attempts else ""
            if attempts:
                app.audit.log("model", f"switched to {label}", actor=who.actor, target=model.id, status="switched", run_id=who.run_id, reason=reason, previous=previous)
                app.bus.publish("model.switched", run_id=who.run_id, model=model.id, label=label, previous=previous, reason=reason)
            yield Using(provider.id, model.model, model.id, label, self.locality(provider, model), previous if attempts else "", reason)

            for attempt in range(routing.max_retries + 1):
                sent_text = False
                try:
                    async for event in self._attempt(provider, model, req, who, attempt):
                        if isinstance(event, Delta):
                            sent_text = True
                        yield event
                    return
                except ProviderError as exc:
                    failed_at = time.perf_counter()
                    self._count(provider, model, error=True)
                    app.metrics.record("llm.failure", 1, model=model.id, kind=exc.kind)
                    log.info("model %s failed: %s %s", model.id, exc.kind, exc.message)
                    if sent_text:
                        yield Reset(exc.message)
                    wait = self._retry_delay(exc, attempt)
                    if wait is not None:
                        app.metrics.record("llm.retry", 1, model=model.id)
                        app.bus.publish("model.retry", run_id=who.run_id, model=model.id, label=label, reason=exc.message, wait_s=round(wait, 2), attempt=attempt + 1)
                        await asyncio.sleep(wait)
                        continue
                    self._mark(provider, model, exc)
                    app.audit.log("model", f"{label} could not answer", actor=who.actor, target=model.id, status="failed", run_id=who.run_id, error_kind=exc.kind, error=exc.message)
                    attempts.append({"id": model.id, "label": label, "reason": exc.message})
                    previous = label
                    break
        raise AllModelsFailed(attempts)

    def _retry_delay(self, exc: ProviderError, attempt: int) -> float | None:
        """Seconds to wait before trying the same model again, or None to move on."""
        routing = self._app.settings.current.routing
        if exc.kind not in RETRYABLE or attempt >= routing.max_retries:
            return None
        if exc.kind == "network" and "cannot be reached" in exc.message and attempt >= 1:
            return None  # refused twice: it is off, not flaky
        delay = min(routing.backoff_base_s * 2**attempt, routing.backoff_max_s) * random.uniform(0.7, 1.3)  # noqa: S311
        if exc.retry_after is not None:
            if exc.retry_after > routing.inline_wait_s:
                return None
            delay = max(delay, exc.retry_after)
        elif exc.kind == "rate_limit" and delay > routing.inline_wait_s:
            return None
        return delay

    async def _attempt(self, provider: ProviderConfig, model: ModelConfig, req: ChatRequest, who: Requester, attempt: int) -> Stream:
        adapter = self.adapter(provider)
        reserve = (req.max_output or model.max_output) + sum(estimate_tokens(str(t.schema) + t.description) for t in req.tools)
        budget = max(512, model.context_budget - min(reserve, model.context_budget // 2))
        fitted = replace(req, messages=fit_messages(req.messages, budget))
        if attempt and provider.kind == "ollama":
            fitted.think = False  # small local models sometimes think without ever answering
        json_mode = bool(req.tools) and model.tools == "json"
        if json_mode:
            fitted = jsontools.wrap_request(fitted)
        async with self._slot(provider, model):
            self._count(provider, model, request=True)
            started = time.perf_counter()
            first = None
            source = adapter.stream(fitted, model)
            events = jsontools.unwrap(source, req.tools) if json_mode else source
            text_len = 0
            async for event in events:
                if first is None and not isinstance(event, Done):
                    first = (time.perf_counter() - started) * 1000
                    self._app.metrics.record("llm.ttft_ms", first, model=model.id)
                if isinstance(event, Delta):
                    text_len += estimate_tokens(event.text)
                if isinstance(event, Done):
                    usage = event.usage
                    if not usage.tokens_in:
                        usage.tokens_in, usage.estimated = sum(map(message_tokens, fitted.messages)), True
                    if not usage.tokens_out:
                        usage.tokens_out, usage.estimated = text_len, True
                    total = (time.perf_counter() - started) * 1000
                    self._app.metrics.record("llm.total_ms", total, model=model.id)
                    if usage.load_ms and usage.load_ms > 50:
                        self._app.metrics.record("llm.load_ms", usage.load_ms, model=model.id)
                    if usage.tokens_per_s:
                        self._app.metrics.record("llm.tokens_per_s", usage.tokens_per_s, model=model.id)
                    self._count(provider, model, usage)
                    self._mark_ok(provider, model, first or total)
                    self._app.audit.log("model", f"answered with {model.label or model.id}", actor=who.actor, target=model.id, run_id=who.run_id, duration_ms=total, provider=provider.id, tokens_in=usage.tokens_in, tokens_out=usage.tokens_out)
                yield event

    @asynccontextmanager
    async def _slot(self, provider: ProviderConfig, model: ModelConfig) -> AsyncIterator[None]:
        if self.locality(provider, model) != "local":
            async with self._cloud:
                yield
            return
        async with self._local:
            if provider.kind == "ollama":
                await self._make_room(self.adapter(provider), model)  # type: ignore[arg-type]
            yield

    async def _make_room(self, adapter: OllamaAdapter, model: ModelConfig) -> None:
        """Keeps one local model loaded at a time and refuses to push the computer into swapping."""
        loaded = await adapter.loaded()
        names = {m["name"] for m in loaded}
        if model.model in names or f"{model.model}:latest" in names:
            return
        if model.model not in self._sizes:
            self._sizes = {m.id: m.size_bytes or 0 for m in await adapter.list_models()}
        size = self._sizes.get(model.model) or self._sizes.get(f"{model.model}:latest") or 0
        need = size * 1.2 / 1048576 + self._app.settings.current.performance.min_free_ram_mb
        if loaded and psutil.virtual_memory().available / 1048576 < need:
            for other in loaded:
                await adapter.unload(other["name"])
            await asyncio.sleep(0.5)
        free = psutil.virtual_memory().available / 1048576
        if size and not self._app.hardware.get("cuda") and free < need:
            raise ProviderError("resource", f"Loading this model needs about {need / 1024:.1f} GB of free memory and only {free / 1024:.1f} GB is free. Close some programs or choose a smaller model.")

    # -- one-shot helpers ---------------------------------------------------------------------
    async def complete(self, req: ChatRequest, role: str, who: Requester, memory: dict[str, Any] | None = None) -> tuple[str, Using | None]:
        text, using = "", None
        async for event in self.stream(req, role, who, memory):
            if isinstance(event, Delta):
                text += event.text
            elif isinstance(event, Reset):
                text = ""
            elif isinstance(event, Using):
                using = event
        return text.strip(), using

    async def embed(self, texts: list[str]) -> tuple[list[list[float]], str] | None:
        """Embeddings for memory search. Stays on this computer unless the owner allowed cloud use."""
        allow_cloud = self._app.settings.current.routing.private_data_to_cloud == "allow"
        for provider, model in self.chain("embedding"):
            if self.why_unavailable(provider, model):
                continue
            try:
                if not allow_cloud and not await self._confirm_local(provider, model):
                    continue
                async with self._slot(provider, model):
                    vectors = await self.adapter(provider).embed(model, texts)
                self._count(provider, model, request=True)
                return vectors, model.id
            except ProviderError as exc:
                self._mark(provider, model, exc)
        return None

    def overview(self) -> list[dict[str, Any]]:
        """Everything the AI Models page shows about each model. Quota numbers name their source."""
        s = self._app.settings.current
        out = []
        for model in s.models:
            provider = s.provider(model.provider)
            health = self.health(model.id)
            whole = self.health(f"provider:{model.provider}")
            shown = whole if whole.blocked() or whole.status not in ("ok", "unknown") else health
            official = self._official.get(f"{model.provider}/{model.model}") or self._official.get(model.provider)
            if official and provider and official.get("reset_at") and official["reset_at"] < time.time():
                official = None
            used = self.usage_today(provider, model) if provider else {}
            state, why = self.state(provider, model)
            out.append({
                **model.model_dump(mode="json"), "provider_name": provider.name if provider else model.provider, "locality": self.locality(provider, model) if provider else "",
                "tier": provider.tier if provider else "", "health": asdict(shown), "state": state, "usable": state in ("ready", "untried"),
                "why": why, "used_today": used, "official_quota": official,
                "own_limit": model.daily_request_limit, "resets_at": next_reset(provider) if provider and self.locality(provider, model) == "cloud" else None,
            })  # fmt: skip
        return out

    async def close(self) -> None:
        await self.client.aclose()


def _clock(at: float | None) -> str:
    if not at:
        return ""
    seconds = at - time.time()
    if seconds < 90:
        return f"in {max(1, int(seconds))} s"
    return "at " + time.strftime("%H:%M" if seconds < 86400 else "%d %b %H:%M", time.localtime(at))
