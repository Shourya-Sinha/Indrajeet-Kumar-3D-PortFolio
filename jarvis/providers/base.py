"""What every provider adapter offers, and the HTTP plumbing they share."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx

from ..config.settings import ModelConfig, ProviderConfig
from .types import ChatRequest, ProviderError, RemoteModel, Stream

OnQuota = Callable[[dict[str, Any]], None]


class Adapter:
    kind = ""

    def __init__(self, config: ProviderConfig, key: str | None, client: httpx.AsyncClient) -> None:
        self.config = config
        self.key = key
        self.client = client
        self.quirks: set[str] = set()  # request fields this server turned out not to accept
        self.on_quota: OnQuota = lambda _info: None

    # -- to implement -------------------------------------------------------------------------
    def stream(self, req: ChatRequest, model: ModelConfig) -> Stream:
        raise NotImplementedError

    async def list_models(self) -> list[RemoteModel]:
        raise NotImplementedError

    async def embed(self, model: ModelConfig, texts: list[str]) -> list[list[float]]:
        raise ProviderError("model", f"{self.config.name} has no embedding support in JARVIS.")

    async def official_quota(self) -> dict[str, Any] | None:
        """Quota from an official endpoint, when the provider has one."""
        return None

    def headers(self) -> dict[str, str]:
        return dict(self.config.headers)

    def error_from(self, status: int, body: Any, text: str, headers: httpx.Headers) -> ProviderError:
        raise NotImplementedError

    # -- shared -------------------------------------------------------------------------------
    def url(self, path: str) -> str:
        return f"{self.config.base_url}{path}"

    def _transport_error(self, exc: Exception, timeout: float | None = None) -> ProviderError:
        name = self.config.name
        if isinstance(exc, httpx.ConnectTimeout | httpx.ConnectError):
            hint = "Is it running?" if self.config.locality == "local" else "Check the internet connection."
            return ProviderError("network", f"{name} cannot be reached at {self.config.base_url}. {hint}", scope="provider")
        if isinstance(exc, httpx.TimeoutException):
            return ProviderError("timeout", f"{name} sent nothing for {timeout:.0f} s." if timeout else f"{name} did not answer in time.")
        return ProviderError("network", f"The connection to {name} broke ({type(exc).__name__}).", scope="provider")

    def _raise_for(self, status: int, raw: bytes, headers: httpx.Headers) -> None:
        text = raw.decode("utf-8", errors="replace")
        try:
            body = json.loads(text)
        except ValueError:
            body = {}
        raise self.error_from(status, body, text[:1000], headers)

    @asynccontextmanager
    async def _post_stream(self, url: str, payload: dict[str, Any], timeout: float) -> AsyncIterator[httpx.Response]:
        limits = httpx.Timeout(timeout, connect=10, write=60, pool=10)
        try:
            async with self.client.stream("POST", url, json=payload, headers=self.headers(), timeout=limits) as response:
                if response.status_code >= 400:
                    self._raise_for(response.status_code, await response.aread(), response.headers)
                yield response
        except httpx.HTTPError as exc:
            raise self._transport_error(exc, timeout) from exc

    async def _json(self, method: str, url: str, payload: Any = None, timeout: float = 20) -> Any:
        try:
            response = await self.client.request(method, url, json=payload, headers=self.headers(), timeout=httpx.Timeout(timeout, connect=8))
        except httpx.HTTPError as exc:
            raise self._transport_error(exc, timeout) from exc
        if response.status_code >= 400:
            self._raise_for(response.status_code, response.content, response.headers)
        try:
            return response.json() if response.content else {}
        except ValueError as exc:
            raise ProviderError("server", f"{self.config.name} answered with something that is not JSON.") from exc


async def sse(response: httpx.Response) -> AsyncIterator[tuple[str, str]]:
    """(event, data) pairs. Accepts LF and CRLF, comments and multi-line data."""
    event, data = "", []
    async for line in response.aiter_lines():
        line = line.rstrip("\r")
        if not line:
            if data:
                yield event, "\n".join(data)
            event, data = "", []
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
        elif line.startswith("event:"):
            event = line[6:].strip()
    if data:
        yield event, "\n".join(data)


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)[:64]


def parse_args(raw: str | dict[str, Any] | None) -> dict[str, Any]:
    """Arguments a model produced. Anything unusable becomes a marker the validator rejects clearly."""
    if isinstance(raw, dict):
        return raw
    if not raw or not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except ValueError:
        return {"_unreadable_arguments": raw[:300]}
    return value if isinstance(value, dict) else {"_unreadable_arguments": raw[:300]}


def error_text(body: Any, fallback: str) -> str:
    """The human part of the many error shapes providers use."""
    if isinstance(body, list) and body:
        body = body[0]
    if isinstance(body, dict):
        err = body.get("error", body)
        if isinstance(err, str):
            return err
        if isinstance(err, dict):
            for key in ("message", "detail", "msg"):
                if isinstance(err.get(key), str):
                    return err[key]
        if isinstance(body.get("message"), str):
            return body["message"]
    return fallback.strip()[:300] or "no details"
