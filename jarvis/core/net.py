"""The HTTP client for everything tools fetch from the internet.

The address is checked at the moment of connecting, and exactly the checked address is used. A host
name that points to a public server during the check and to the home router a second later gains nothing.
Every redirect passes through the same check.
"""

from __future__ import annotations

import asyncio
import socket
from collections.abc import Callable, Iterable
from typing import Any

import httpcore
import httpx

from ..security.levels import PolicyDenied
from ..security.urls import is_public_ip

AGENT = "Mozilla/5.0 (compatible; JARVIS personal assistant)"


class GuardedBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, allow_private: Callable[[str], bool], own_port: int) -> None:
        self._inner = httpcore.AnyIOBackend()
        self._allow_private = allow_private
        self._own_port = own_port

    async def connect_tcp(self, host: str, port: int, timeout: float | None = None, local_address: str | None = None, socket_options: Iterable[Any] | None = None) -> httpcore.AsyncNetworkStream:
        try:
            async with asyncio.timeout(min(timeout or 10, 10)):
                infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, TimeoutError) as exc:
            raise httpcore.ConnectError(f"{host} could not be found") from exc
        addresses = list(dict.fromkeys(info[4][0] for info in infos))
        private = [ip for ip in addresses if not is_public_ip(ip)]
        if private and port == self._own_port:
            raise PolicyDenied("Tools may not call JARVIS's own control interface.")
        if private and not self._allow_private(host):
            raise PolicyDenied(f"{host} is on this computer or the local network ({private[0]}).")
        error: Exception | None = None
        for ip in addresses:
            try:
                return await self._inner.connect_tcp(ip, port, timeout=timeout, local_address=local_address, socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                error = exc
        raise error or httpcore.ConnectError(f"{host} has no address")

    async def connect_unix_socket(self, *_args: Any, **_kw: Any) -> httpcore.AsyncNetworkStream:
        raise PolicyDenied("Only http and https addresses are allowed.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def guarded_client(own_port: int, *, allow_private: Callable[[str], bool] = lambda _host: False, timeout: float = 20, **options: Any) -> httpx.AsyncClient:
    transport = httpx.AsyncHTTPTransport(retries=0, verify=options.pop("verify", True))
    transport._pool._network_backend = GuardedBackend(allow_private, own_port)  # httpx has no public setting for this; a test watches it
    headers = {"User-Agent": AGENT, **options.pop("headers", {})}
    return httpx.AsyncClient(transport=transport, trust_env=False, timeout=timeout, headers=headers, **options)


async def read_limited(response: httpx.Response, limit: int) -> tuple[bytes, bool]:
    """The body up to a limit, so a huge or endless page cannot fill the memory. (data, was it cut)"""
    data = bytearray()
    async for chunk in response.aiter_bytes():
        data += chunk
        if len(data) > limit:
            return bytes(data[:limit]), True
    return bytes(data), False
