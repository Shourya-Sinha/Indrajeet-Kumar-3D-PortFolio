"""Any API that speaks the Anthropic messages protocol."""

from __future__ import annotations

import base64
import json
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

VERSION = "2023-06-01"


class AnthropicAdapter(Adapter):
    kind = "anthropic"

    def headers(self) -> dict[str, str]:
        return {"anthropic-version": VERSION, **self.config.headers, **({"x-api-key": self.key} if self.key else {})}

    def _blocks(self, m: Message) -> list[dict[str, Any]]:
        if m.role == "tool":
            return [{"type": "tool_result", "tool_use_id": m.call_id, "content": m.text or "(empty)"}]
        blocks: list[dict[str, Any]] = [{"type": "image", "source": {"type": "base64", "media_type": i.mime, "data": base64.b64encode(i.data).decode()}} for i in m.images]
        if m.text.strip():
            blocks.append({"type": "text", "text": m.text})
        blocks += [{"type": "tool_use", "id": c.id, "name": safe_name(c.name), "input": c.args} for c in m.tool_calls]
        return blocks

    def payload(self, req: ChatRequest, model: ModelConfig) -> dict[str, Any]:
        turns: list[dict[str, Any]] = []
        for m in req.messages:
            if m.role == "system":
                continue
            role = "assistant" if m.role == "assistant" else "user"
            blocks = self._blocks(m)
            if not blocks:
                continue
            if turns and turns[-1]["role"] == role:  # roles must alternate
                turns[-1]["content"] += blocks
            else:
                turns.append({"role": role, "content": blocks})
        if turns and turns[0]["role"] == "assistant":
            turns.insert(0, {"role": "user", "content": [{"type": "text", "text": "(earlier conversation)"}]})
        body: dict[str, Any] = {"model": model.model, "messages": turns, "max_tokens": req.max_output or model.max_output, "stream": True}
        if system := "\n\n".join(m.text for m in req.messages if m.role == "system" and m.text):
            body["system"] = system
        temperature = req.temperature if req.temperature is not None else model.temperature
        if temperature is not None:
            body["temperature"] = min(temperature, 1.0)
        if req.tools:
            body["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.schema} for t in req.tools]
        return body

    async def stream(self, req: ChatRequest, model: ModelConfig) -> Stream:  # type: ignore[override]
        blocks: dict[int, dict[str, Any]] = {}
        usage, finish, got = Usage(), "", False
        async with self._post_stream(self.url("/v1/messages"), self.payload(req, model), model.timeout_s) as response:
            if (left := response.headers.get("anthropic-ratelimit-requests-remaining", "")).isdigit():
                limit = response.headers.get("anthropic-ratelimit-requests-limit", "")
                self.on_quota({"model": model.model, "remaining": int(left), "limit": int(limit) if limit.isdigit() else None, "reset_at": None, "source": "response headers"})
            async for _name, data in sse(response):
                event = json.loads(data)
                kind = event.get("type")
                if kind == "message_start":
                    usage.tokens_in = event["message"].get("usage", {}).get("input_tokens", 0)
                elif kind == "content_block_start":
                    blocks[event["index"]] = {**event["content_block"], "json": ""}
                elif kind == "content_block_delta":
                    delta = event["delta"]
                    if delta["type"] == "text_delta":
                        got = True
                        yield Delta(delta["text"])
                    elif delta["type"] == "input_json_delta":
                        blocks[event["index"]]["json"] += delta["partial_json"]
                    elif delta["type"] == "thinking_delta":
                        yield Thinking(delta["thinking"])
                elif kind == "content_block_stop":
                    block = blocks.get(event["index"], {})
                    if block.get("type") == "tool_use":
                        got = True
                        yield Call(ToolCall(block["id"], block["name"], parse_args(block["json"] or block.get("input"))))
                elif kind == "message_delta":
                    finish = event["delta"].get("stop_reason") or finish
                    usage.tokens_out = event.get("usage", {}).get("output_tokens", usage.tokens_out)
                elif kind == "error":
                    status = {"overloaded_error": 529, "rate_limit_error": 429, "api_error": 500}.get(event["error"].get("type"), 500)
                    raise self.error_from(status, event, data[:500], response.headers)
        if finish == "refusal":
            raise ProviderError("blocked", f"{self.config.name} declined to answer this request.")
        if not got:
            raise ProviderError("empty", f"{model.model} returned an empty answer.")
        yield Done(usage, {"end_turn": "stop", "max_tokens": "length", "tool_use": "tool_calls"}.get(finish, finish or "stop"))

    def error_from(self, status: int, body: Any, text: str, headers: httpx.Headers) -> ProviderError:
        name, message = self.config.name, error_text(body, text)
        after = parse_duration(headers.get("retry-after"))
        low = message.lower()
        if "credit balance" in low or ("billing" in low and status in (400, 402, 403)):
            return ProviderError("credit", f"{name} reports no credit left.", status=status, scope="provider")
        if status == 401:
            return ProviderError("auth", f"{name} rejected the API key.", status=status, scope="provider")
        if status == 403:
            return ProviderError("permission", f"{name} refused access: {message}", status=status)
        if status == 404:
            return ProviderError("model", f"{name} does not offer this model: {message}", status=status)
        if status == 429:
            if "per day" in low or "daily" in low:
                return ProviderError("quota", f"{name}'s daily limit is used up: {message}", status=status, retry_after=after)
            return ProviderError("rate_limit", f"{name} asked to slow down: {message}", status=status, retry_after=after)
        if status == 413 or "prompt is too long" in low:
            return ProviderError("context", f"The conversation is too long for this model: {message}", status=status)
        if status >= 500:
            return ProviderError("server", f"{name} is overloaded or has a problem (HTTP {status}).", status=status, retry_after=after)
        return ProviderError("request", f"{name} did not accept the request: {message}", status=status)

    async def list_models(self) -> list[RemoteModel]:
        body = await self._json("GET", self.url("/v1/models?limit=100"))
        return [RemoteModel(m["id"], m.get("display_name", ""), tools=True, vision=True) for m in body.get("data", [])]
