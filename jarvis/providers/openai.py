"""Any API that speaks the OpenAI chat-completions protocol."""

from __future__ import annotations

import base64
import json
import re
import time
from typing import Any

import httpx

from ..config.settings import ModelConfig
from .base import Adapter, error_text, parse_args, safe_name, sse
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
    parse_duration,
)

_DAILY = re.compile(r"per[ -]day|\b[RT]PD\b|daily|free-models-per-day", re.I)
_CONTEXT = re.compile(r"context[ _]length|maximum context|too many tokens|request too large|prompt is too long|reduce the length|context window", re.I)


class OpenAIAdapter(Adapter):
    kind = "openai"

    def headers(self) -> dict[str, str]:
        out = {**self.config.headers}
        if self.key:
            out["Authorization"] = f"Bearer {self.key}"
        return out

    # -- request ------------------------------------------------------------------------------
    def _message(self, m: Message) -> dict[str, Any]:
        if m.role == "tool":
            return {"role": "tool", "tool_call_id": m.call_id, "content": m.text or "(empty)"}
        if m.role == "assistant":
            out: dict[str, Any] = {"role": "assistant", "content": m.text or None}
            if m.tool_calls:
                out["tool_calls"] = [
                    {"id": c.id, "type": "function", "function": {"name": safe_name(c.name), "arguments": json.dumps(c.args, ensure_ascii=False)}} for c in m.tool_calls
                ]
            elif not m.text:
                out["content"] = ""
            return out
        if m.images:
            parts: list[dict[str, Any]] = [{"type": "text", "text": m.text or "See the image."}]
            parts += [{"type": "image_url", "image_url": {"url": f"data:{i.mime};base64,{base64.b64encode(i.data).decode()}"}} for i in m.images]
            return {"role": m.role, "content": parts}
        return {"role": m.role, "content": m.text}

    def payload(self, req: ChatRequest, model: ModelConfig) -> dict[str, Any]:
        body: dict[str, Any] = {"model": model.model, "messages": [self._message(m) for m in req.messages], "stream": True}
        limit = req.max_output or model.max_output
        body["max_completion_tokens" if "max_tokens" in self.quirks else "max_tokens"] = limit
        if "stream_options" not in self.quirks:
            body["stream_options"] = {"include_usage": True}
        temperature = req.temperature if req.temperature is not None else model.temperature
        if temperature is not None and "temperature" not in self.quirks:
            body["temperature"] = temperature
        if req.tools:
            body["tools"] = [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.schema}} for t in req.tools]
        return body

    # -- response -----------------------------------------------------------------------------
    async def stream(self, req: ChatRequest, model: ModelConfig) -> Stream:  # type: ignore[override]
        for attempt in range(3):
            try:
                async for event in self._stream_once(req, model):
                    yield event
                return
            except ProviderError as exc:
                # Servers differ in which optional fields they accept. Learn and repeat once per field.
                field = next((f for f in ("stream_options", "max_tokens", "temperature") if f in exc.message and f not in self.quirks), None)
                if exc.kind != "request" or not field or attempt == 2:
                    raise
                self.quirks.add(field)

    async def _stream_once(self, req: ChatRequest, model: ModelConfig) -> Stream:
        calls: dict[int, dict[str, Any]] = {}
        usage, finish, got_text = Usage(), "", False
        async with self._post_stream(self.url("/chat/completions"), self.payload(req, model), model.timeout_s) as response:
            self._read_limits(model.model, response.headers)
            async for _event, data in sse(response):
                if data.strip() == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                if chunk.get("error"):
                    code = chunk["error"].get("code") if isinstance(chunk["error"], dict) else None
                    raise self.error_from(code if isinstance(code, int) else 502, chunk, data[:500], response.headers)
                if u := chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage"):
                    usage.tokens_in, usage.tokens_out = u.get("prompt_tokens") or 0, u.get("completion_tokens") or 0
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if thought := delta.get("reasoning_content") or delta.get("reasoning"):
                        yield Thinking(thought if isinstance(thought, str) else "")
                    if text := delta.get("content"):
                        got_text = True
                        yield Delta(text if isinstance(text, str) else "".join(p.get("text", "") for p in text if isinstance(p, dict)))
                    for part in delta.get("tool_calls") or []:
                        slot = calls.setdefault(part.get("index", len(calls)), {"id": "", "name": "", "args": ""})
                        slot["id"] = part.get("id") or slot["id"]
                        fn = part.get("function") or {}
                        slot["name"] += fn.get("name") or ""
                        args = fn.get("arguments")
                        slot["args"] += json.dumps(args) if isinstance(args, dict) else args or ""
                    finish = choice.get("finish_reason") or finish
        if finish == "content_filter":
            raise ProviderError("blocked", f"{self.config.name} blocked the answer with its content filter.")
        for index in sorted(calls):
            slot = calls[index]
            yield Call(ToolCall(slot["id"] or f"call_{index}_{time.time_ns()}", slot["name"], parse_args(slot["args"])))
        if not calls and not got_text:
            if finish == "length":
                raise ProviderError("context", f"{model.model} used its whole output limit before writing an answer. Raise 'max output' for this model.")
            raise ProviderError("empty", f"{model.model} returned an empty answer.")
        yield Done(usage, finish or "stop")

    def _read_limits(self, model: str, headers: httpx.Headers) -> None:
        # Some services count "requests" per day, others per minute and name the daily one "requests-day".
        kind = "requests-day" if "x-ratelimit-remaining-requests-day" in headers else "requests"
        if (left := headers.get(f"x-ratelimit-remaining-{kind}")) and left.isdigit():
            limit = headers.get(f"x-ratelimit-limit-{kind}", "")
            reset = parse_duration(headers.get(f"x-ratelimit-reset-{kind}"))
            if reset and reset > 1e9:  # a point in time instead of a duration
                reset -= time.time()
            self.on_quota({"model": model, "remaining": int(left), "limit": int(limit) if limit.isdigit() else None, "reset_at": time.time() + reset if reset else None, "source": "response headers"})

    # -- errors -------------------------------------------------------------------------------
    def error_from(self, status: int, body: Any, text: str, headers: httpx.Headers) -> ProviderError:
        name, message = self.config.name, error_text(body, text)
        err = body.get("error") if isinstance(body, dict) else None
        err = err if isinstance(err, dict) else {}
        code = str(err.get("code") or err.get("type") or "")
        after = parse_duration(headers.get("retry-after"))
        if after is None and (found := re.search(r"try again in ([\d.]+(?:ms|s|m|h)[\d.hms]*)", message)):
            after = parse_duration(found.group(1))

        if code == "insufficient_quota" or status == 402:
            return ProviderError("credit", f"{name} reports no credit left: {message}", status=status, scope="provider")
        if status == 429:
            meta = (err.get("metadata") or {}).get("headers") or {}
            reset = meta.get("X-RateLimit-Reset")
            if reset and str(reset).isdigit():
                after = max(0.0, int(reset) / 1000 - time.time())
            if _DAILY.search(message):
                scope = "provider" if "free-models" in message else "model"
                return ProviderError("quota", f"{name}'s daily limit is used up: {message}", status=status, retry_after=after, scope=scope)  # type: ignore[arg-type]
            if _CONTEXT.search(message):
                return ProviderError("context", f"The request is larger than {name} allows per minute: {message}", status=status)
            return ProviderError("rate_limit", f"{name} asked to slow down: {message}", status=status, retry_after=after)
        if status == 401:
            return ProviderError("auth", f"{name} rejected the API key.", status=status, scope="provider")
        if status == 403:
            return ProviderError("permission", f"{name} refused access: {message}", status=status)
        if status == 404 or code in ("model_not_found", "model_decommissioned"):
            return ProviderError("model", f"{name} does not offer this model: {message}", status=status)
        if status in (408, 504):
            return ProviderError("timeout", f"{name} timed out.", status=status)
        if status == 413 or _CONTEXT.search(message):
            return ProviderError("context", f"The conversation is too long for this model on {name}: {message}", status=status)
        if status >= 500:
            return ProviderError("server", f"{name} has a problem (HTTP {status}): {message}", status=status, retry_after=after)
        return ProviderError("request", f"{name} did not accept the request: {message}", status=status)

    # -- extras -------------------------------------------------------------------------------
    async def list_models(self) -> list[RemoteModel]:
        body = await self._json("GET", self.url("/models"))
        out = []
        for m in body.get("data", body if isinstance(body, list) else []):
            arch, price = m.get("architecture") or {}, m.get("pricing") or {}
            params = m.get("supported_parameters")
            out.append(
                RemoteModel(
                    m["id"], m.get("name") or "", m.get("context_length") or m.get("context_window"), m.get("max_completion_tokens"),
                    ("tools" in params) if params else None, ("image" in arch["input_modalities"]) if arch.get("input_modalities") else None,
                    free=(str(price.get("prompt")) == "0" and str(price.get("completion")) == "0") if price else None,
                )
            )  # fmt: skip
        return out

    async def embed(self, model: ModelConfig, texts: list[str]) -> list[list[float]]:
        body = await self._json("POST", self.url("/embeddings"), {"model": model.model, "input": texts}, model.timeout_s)
        return [d["embedding"] for d in sorted(body["data"], key=lambda d: d.get("index", 0))]

    async def official_quota(self) -> dict[str, Any] | None:
        if not self.config.quota_path:
            return None
        data = (await self._json("GET", self.url(self.config.quota_path))).get("data", {})
        free = data.get("free_model_daily_requests")
        info: dict[str, Any] = {"source": "official key endpoint", "credit_remaining": data.get("limit_remaining"), "usage": data.get("usage")}
        if isinstance(free, dict):
            info.update(remaining=free.get("remaining"), limit=free.get("limit"))
        return info

    async def transcribe(self, model: str, wav: bytes, language: str | None, timeout: float = 60) -> dict[str, Any]:
        data = {"model": model, "response_format": "verbose_json", **({"language": language} if language else {})}
        for attempt in (1, 2):  # an idle connection the server has closed fails at once: a second try opens a new one
            try:
                response = await self.client.post(self.url("/audio/transcriptions"), headers=self.headers(), data=data, files={"file": ("speech.wav", wav, "audio/wav")}, timeout=timeout)
                break
            except httpx.HTTPError as exc:
                if attempt == 2 or isinstance(exc, httpx.TimeoutException):
                    raise self._transport_error(exc, timeout) from exc
        if response.status_code >= 400:
            self._raise_for(response.status_code, response.content, response.headers)
        return response.json()
