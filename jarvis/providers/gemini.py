"""Google Gemini through generateContent."""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import httpx

from ..config.settings import ModelConfig
from .base import Adapter, error_text, safe_name, sse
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

# Gemini 3 and later reject tool calls that come back without the signature they were issued with.
# Calls that another model made have none, so Google documents this placeholder for them.
NO_SIGNATURE = "skip_thought_signature_validator"
_SCHEMA_KEYS = {
    "type", "format", "description", "nullable", "enum", "items", "properties", "required", "minimum", "maximum", "minItems", "maxItems",
    "minLength", "maxLength", "anyOf",
}  # fmt: skip


def to_schema(node: Any) -> Any:
    """Gemini accepts a subset of JSON Schema and rejects unknown keywords."""
    if isinstance(node, list):
        return [to_schema(n) for n in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key == "properties":
            out[key] = {name: to_schema(sub) for name, sub in value.items()}
        elif key == "const":
            out["enum"] = [str(value)]
        elif key in _SCHEMA_KEYS:
            out[key] = to_schema(value) if isinstance(value, dict | list) and key != "enum" and key != "required" else value
    return out


class GeminiAdapter(Adapter):
    kind = "gemini"

    def headers(self) -> dict[str, str]:
        return {**self.config.headers, **({"x-goog-api-key": self.key} if self.key else {})}

    def _tag(self, model: ModelConfig) -> str:
        return f"{self.config.id}/{model.model}"

    def payload(self, req: ChatRequest, model: ModelConfig) -> dict[str, Any]:
        contents: list[dict[str, Any]] = []

        def add(role: str, parts: list[dict[str, Any]]) -> None:
            if not parts:
                return
            if contents and contents[-1]["role"] == role:
                contents[-1]["parts"] += parts
            else:
                contents.append({"role": role, "parts": parts})

        tag = self._tag(model)
        for m in req.messages:
            if m.role == "system":
                continue
            if m.role == "tool":
                add("user", [{"functionResponse": {"name": safe_name(m.tool_name), "response": {"result": m.text or "(empty)"}}}])
            elif m.role == "user":
                parts: list[dict[str, Any]] = [{"inlineData": {"mimeType": i.mime, "data": base64.b64encode(i.data).decode()}} for i in m.images]
                add("user", [*parts, {"text": m.text or "See the image."}])
            else:
                add("model", self._assistant_parts(m, tag))
        generation: dict[str, Any] = {"maxOutputTokens": req.max_output or model.max_output}
        temperature = req.temperature if req.temperature is not None else model.temperature
        if temperature is not None:
            generation["temperature"] = temperature
        body: dict[str, Any] = {"contents": contents, "generationConfig": generation}
        if system := "\n\n".join(m.text for m in req.messages if m.role == "system" and m.text):
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if req.tools:
            body["tools"] = [{"functionDeclarations": [self._declaration(t.name, t.description, t.schema) for t in req.tools]}]
        return body

    @staticmethod
    def _declaration(name: str, description: str, schema: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {"name": name, "description": description}
        if schema.get("properties"):
            out["parameters"] = to_schema(schema)
        return out

    @staticmethod
    def _assistant_parts(m: Message, tag: str) -> list[dict[str, Any]]:
        parts: list[dict[str, Any]] = []
        if m.text:
            part: dict[str, Any] = {"text": m.text}
            if m.meta.get("tag") == tag and m.meta.get("signature"):
                part["thoughtSignature"] = m.meta["signature"]
            parts.append(part)
        for index, call in enumerate(m.tool_calls):
            part = {"functionCall": {"name": safe_name(call.name), "args": call.args}}
            if call.meta.get("tag") == tag:
                if call.meta.get("signature"):
                    part["thoughtSignature"] = call.meta["signature"]
            elif index == 0:
                part["thoughtSignature"] = NO_SIGNATURE
            parts.append(part)
        return parts

    async def stream(self, req: ChatRequest, model: ModelConfig) -> Stream:  # type: ignore[override]
        usage, finish, got, text_signature = Usage(), "", False, ""
        tag = self._tag(model)
        url = self.url(f"/v1beta/models/{model.model}:streamGenerateContent?alt=sse")
        async with self._post_stream(url, self.payload(req, model), model.timeout_s) as response:
            async for _name, data in sse(response):
                chunk = json.loads(data)
                if "error" in chunk:
                    raise self.error_from(int(chunk["error"].get("code") or 500), chunk, data[:500], response.headers)
                if reason := (chunk.get("promptFeedback") or {}).get("blockReason"):
                    raise ProviderError("blocked", f"{self.config.name} blocked the request ({reason}).")
                if u := chunk.get("usageMetadata"):
                    usage.tokens_in = u.get("promptTokenCount") or usage.tokens_in
                    usage.tokens_out = (u.get("candidatesTokenCount") or 0) + (u.get("thoughtsTokenCount") or 0)
                for candidate in chunk.get("candidates") or []:
                    finish = candidate.get("finishReason") or finish
                    for part in (candidate.get("content") or {}).get("parts") or []:
                        signature = part.get("thoughtSignature")
                        if call := part.get("functionCall"):
                            got = True
                            meta = {"tag": tag, **({"signature": signature} if signature else {})}
                            yield Call(ToolCall(call.get("id") or f"call_{time.time_ns()}", call["name"], call.get("args") or {}, meta))
                        elif part.get("thought"):
                            yield Thinking(part.get("text") or "")
                        else:
                            text_signature = signature or text_signature
                            if part.get("text"):
                                got = True
                                yield Delta(part["text"])
        if finish in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
            raise ProviderError("blocked", f"{self.config.name} stopped the answer ({finish.lower()}).")
        if not got:
            if finish == "MAX_TOKENS":
                raise ProviderError("context", f"{model.model} used its whole output limit before writing an answer. Raise 'max output' for this model.")
            raise ProviderError("empty", f"{model.model} returned an empty answer ({finish or 'no reason given'}).")
        yield Done(usage, {"STOP": "stop", "MAX_TOKENS": "length"}.get(finish, finish.lower() or "stop"), {"tag": tag, "signature": text_signature} if text_signature else {})

    def error_from(self, status: int, body: Any, text: str, headers: httpx.Headers) -> ProviderError:
        name, message = self.config.name, error_text(body, text)
        if isinstance(body, list):
            body = body[0] if body else {}
        details = (body.get("error") or {}).get("details") or [] if isinstance(body, dict) else []
        reasons = {d.get("reason") for d in details}
        if status == 401 or "API_KEY_INVALID" in reasons or "api key not valid" in message.lower() or "api key expired" in message.lower():
            return ProviderError("auth", f"{name} rejected the API key.", status=status, scope="provider")
        if status == 429:
            delay = next((parse_duration(d.get("retryDelay")) for d in details if str(d.get("@type", "")).endswith("RetryInfo")), None)
            quota_ids = [v.get("quotaId", "") for d in details if str(d.get("@type", "")).endswith("QuotaFailure") for v in d.get("violations") or []]
            if any("PerDay" in q for q in quota_ids):
                # retryDelay is short even for daily limits, so it is not used here.
                return ProviderError("quota", f"{name}'s daily limit for this model is used up.", status=status)
            return ProviderError("rate_limit", f"{name} asked to slow down (limit per minute).", status=status, retry_after=delay)
        if status == 403:
            return ProviderError("permission", f"{name} refused access: {message}", status=status)
        if status == 404:
            return ProviderError("model", f"{name} does not offer this model: {message}", status=status)
        if status == 400 and "token count" in message.lower() and "exceeds" in message.lower():
            return ProviderError("context", f"The conversation is too long for this model: {message}", status=status)
        if status >= 500:
            return ProviderError("server", f"{name} is overloaded or has a problem (HTTP {status}).", status=status)
        return ProviderError("request", f"{name} did not accept the request: {message}", status=status)

    async def list_models(self) -> list[RemoteModel]:
        out, token = [], ""
        for _page in range(5):
            body = await self._json("GET", self.url(f"/v1beta/models?pageSize=200{'&pageToken=' + token if token else ''}"))
            for m in body.get("models", []):
                methods = m.get("supportedGenerationMethods") or []
                if "generateContent" in methods or "embedContent" in methods:
                    out.append(RemoteModel(m["name"].removeprefix("models/"), m.get("displayName", ""), m.get("inputTokenLimit"), m.get("outputTokenLimit"), detail={"embedding": "embedContent" in methods}))
            token = body.get("nextPageToken") or ""
            if not token:
                break
        return out

    async def embed(self, model: ModelConfig, texts: list[str]) -> list[list[float]]:
        name = f"models/{model.model}"
        body = {"requests": [{"model": name, "content": {"parts": [{"text": t}]}} for t in texts]}
        return [e["values"] for e in (await self._json("POST", self.url(f"/v1beta/{name}:batchEmbedContents"), body, model.timeout_s))["embeddings"]]
