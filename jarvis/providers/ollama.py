"""Ollama through its native API, which reports load times and lets JARVIS manage models."""

from __future__ import annotations

import base64
import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ..config.settings import ModelConfig
from .base import Adapter, error_text, parse_args, safe_name
from .types import (
    Call,
    ChatRequest,
    Delta,
    Done,
    Message,
    ProviderError,
    RemoteModel,
    Stream,
    Thinking,
    ToolCall,
    Usage,
)


def has_cloud_tag(name: str) -> bool:
    """Ollama names models that run on its own servers `x:cloud` or `x:120b-cloud`."""
    tag = name.lower().rpartition(":")[2] if ":" in name else ""
    return tag == "cloud" or tag.endswith("-cloud")


class OllamaAdapter(Adapter):
    kind = "ollama"
    keep_alive = "10m"

    def headers(self) -> dict[str, str]:
        return {**self.config.headers, **({"Authorization": f"Bearer {self.key}"} if self.key else {})}

    @staticmethod
    def _message(m: Message) -> dict[str, Any]:
        out: dict[str, Any] = {"role": m.role, "content": m.text}
        if m.images:
            out["images"] = [base64.b64encode(i.data).decode() for i in m.images]
        if m.tool_calls:
            out["tool_calls"] = [{"function": {"name": safe_name(c.name), "arguments": c.args}} for c in m.tool_calls]
        if m.role == "tool":
            out["tool_name"] = safe_name(m.tool_name)
        return out

    def payload(self, req: ChatRequest, model: ModelConfig) -> dict[str, Any]:
        options: dict[str, Any] = {"num_ctx": model.context_budget, "num_predict": req.max_output or model.max_output}
        temperature = req.temperature if req.temperature is not None else model.temperature
        if temperature is not None:
            options["temperature"] = temperature
        body: dict[str, Any] = {
            "model": model.model, "messages": [self._message(m) for m in req.messages], "stream": True, "options": options, "keep_alive": self.keep_alive,
        }  # fmt: skip
        think = req.think if req.think is not None else {"on": True, "off": False}.get(model.thinking)
        if think is not None and "think" not in self.quirks:
            body["think"] = think
        if req.tools:
            body["tools"] = [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.schema}} for t in req.tools]
        return body

    async def stream(self, req: ChatRequest, model: ModelConfig) -> Stream:  # type: ignore[override]
        try:
            async for event in self._stream_once(req, model):
                yield event
        except ProviderError as exc:
            if exc.kind != "request" or "think" not in exc.message.lower() or "think" in self.quirks:
                raise
            self.quirks.add("think")  # this model has no thinking switch
            async for event in self._stream_once(req, model):
                yield event

    async def _stream_once(self, req: ChatRequest, model: ModelConfig) -> Stream:
        got, thought, finish, usage = False, False, "", Usage()
        async with self._post_stream(self.url("/api/chat"), self.payload(req, model), model.timeout_s) as response:
            async for line in response.aiter_lines():
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if "error" in chunk:
                    raise self.error_from(500, chunk, line[:500], response.headers)
                message = chunk.get("message") or {}
                if message.get("thinking"):
                    thought = True
                    yield Thinking(message["thinking"])
                if message.get("content"):
                    got = True
                    yield Delta(message["content"])
                for index, call in enumerate(message.get("tool_calls") or []):
                    got = True
                    fn = call.get("function") or {}
                    yield Call(ToolCall(call.get("id") or f"call_{time.time_ns()}_{index}", fn.get("name", ""), parse_args(fn.get("arguments"))))
                if chunk.get("done"):
                    finish = chunk.get("done_reason") or "stop"
                    usage = Usage(chunk.get("prompt_eval_count") or 0, chunk.get("eval_count") or 0)
                    usage.load_ms = (chunk.get("load_duration") or 0) / 1e6
                    if chunk.get("eval_duration") and usage.tokens_out:
                        usage.tokens_per_s = usage.tokens_out / (chunk["eval_duration"] / 1e9)
        if not finish:
            raise ProviderError("network", f"{self.config.name} stopped in the middle of an answer. The model may have run out of memory.")
        if not got:
            why = "only thought about it and wrote no answer" if thought else "returned an empty answer"
            raise ProviderError("empty", f"{model.model} {why}.")
        yield Done(usage, finish)

    def error_from(self, status: int, body: Any, text: str, headers: httpx.Headers) -> ProviderError:
        message = error_text(body, text)
        low = message.lower()
        if status == 404 or ("not found" in low and "model" in low):
            return ProviderError("model", "This model is not installed in Ollama. Download it on the AI Models page.", status=status)
        if "memory" in low and ("require" in low or "insufficient" in low or "out of" in low):
            return ProviderError("resource", f"Not enough memory to load this model: {message}", status=status)
        if status == 401:
            return ProviderError("auth", f"{self.config.name} needs a valid key.", status=status, scope="provider")
        if "does not support tools" in low:
            return ProviderError("request", "This model cannot use tools. Set its tool mode to 'JSON' or 'None'.", status=status)
        if status >= 500:
            return ProviderError("server", f"{self.config.name} failed: {message}", status=status)
        return ProviderError("request", f"{self.config.name} did not accept the request: {message}", status=status)

    # -- model management ---------------------------------------------------------------------
    async def version(self) -> str:
        return (await self._json("GET", self.url("/api/version"), timeout=3)).get("version", "")

    async def list_models(self) -> list[RemoteModel]:
        body = await self._json("GET", self.url("/api/tags"), timeout=5)
        return [RemoteModel(m["name"], size_bytes=m.get("size"), detail={**(m.get("details") or {}), "digest": (m.get("digest") or "")[:12], "remote_host": m.get("remote_host") or ""}) for m in body.get("models", [])]

    async def show(self, name: str) -> dict[str, Any]:
        body = await self._json("POST", self.url("/api/show"), {"model": name})
        info = body.get("model_info") or {}
        return {
            "capabilities": body.get("capabilities") or [], "details": body.get("details") or {},
            "context": next((v for k, v in info.items() if k.endswith(".context_length")), None), "license": (body.get("license") or "")[:400],
        }  # fmt: skip

    async def loaded(self) -> list[dict[str, Any]]:
        body = await self._json("GET", self.url("/api/ps"), timeout=5)
        return [{"name": m["name"], "size": m.get("size"), "vram": m.get("size_vram"), "context": m.get("context_length"), "expires_at": m.get("expires_at")} for m in body.get("models", [])]

    async def load(self, model: ModelConfig) -> None:
        body = {"model": model.model, "messages": [], "keep_alive": self.keep_alive, "options": {"num_ctx": model.context_budget}}
        await self._json("POST", self.url("/api/chat"), body, model.timeout_s)

    async def unload(self, name: str) -> None:
        # A finished request is what makes Ollama let go of a model, and an empty generate may not count as one.
        await self._json("POST", self.url("/api/chat"), {"model": name, "messages": [], "keep_alive": 0}, 30)

    async def delete(self, name: str) -> None:
        await self._json("DELETE", self.url("/api/delete"), {"model": name})

    async def pull(self, name: str) -> AsyncIterator[dict[str, Any]]:
        async with self._post_stream(self.url("/api/pull"), {"model": name, "stream": True}, 120) as response:
            async for line in response.aiter_lines():
                if line.strip():
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise ProviderError("model", f"The download failed: {chunk['error']}")
                    yield chunk

    async def embed(self, model: ModelConfig, texts: list[str]) -> list[list[float]]:
        return (await self._json("POST", self.url("/api/embed"), {"model": model.model, "input": texts, "keep_alive": self.keep_alive}, model.timeout_s))["embeddings"]
