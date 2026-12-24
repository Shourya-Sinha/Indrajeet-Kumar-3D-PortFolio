"""Outbound URL policy. Stops tools from reaching this computer or the local network by accident."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urlsplit

from .levels import PolicyDenied

_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    port = parts.port
    default = {"http": 80, "https": 443}.get(parts.scheme)
    return f"{parts.scheme}://{host}" + (f":{port}" if port and port != default else "")


def is_public_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    inner = addr
    if addr.version == 6:  # an IPv4 address in one of its IPv6 spellings
        inner = addr.ipv4_mapped or addr.sixtofour or (ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF) if addr in _NAT64 else addr)
    return inner.is_global and not addr.is_multicast and not inner.is_multicast


def is_local_address(url: str) -> bool:
    """This computer or the home network, judged from the address alone."""
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    try:
        ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return host == "localhost" or "." not in host or host.endswith((".local", ".lan", ".home", ".internal", ".localhost", ".home.arpa"))
    return not is_public_ip(host)


class UrlPolicy:
    def __init__(self, own_port: int = 0) -> None:
        self.own_port = own_port

    def parse(self, url: str) -> str:
        text = url.strip().replace(" ", "%20")
        if re.search(r"[\x00-\x20\x7f\\]", text):  # browsers and other programs read these in different ways
            raise PolicyDenied(f"{url[:80]!r} is not a clean web address.")
        if "://" not in text:
            text = "https://" + text
        try:
            parts = urlsplit(text)
            _ = parts.port  # raises for "javascript:alert(1)" and the like
        except ValueError:
            raise PolicyDenied(f"'{url[:80]}' is not a web address.") from None
        if parts.scheme not in ("http", "https"):
            raise PolicyDenied(f"Only http and https addresses are allowed, not {parts.scheme}:")
        if not parts.hostname:
            raise PolicyDenied("The address has no host name.")
        if parts.username or parts.password:
            raise PolicyDenied("Addresses with a user name or password in them are not allowed.")
        return text

    async def resolve(self, url: str) -> list[str]:
        parts = urlsplit(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise PolicyDenied(f"{parts.hostname} could not be found ({exc.strerror or exc}).") from exc
        return sorted({info[4][0] for info in infos})

    async def is_private(self, url: str) -> bool:
        return any(not is_public_ip(ip) for ip in await self.resolve(url))

    async def check(self, url: str, *, allow_private: bool = False) -> str:
        text = self.parse(url)
        parts = urlsplit(text)
        ips = await self.resolve(text)
        private = [ip for ip in ips if not is_public_ip(ip)]
        if private and self.own_port and (parts.port or 0) == self.own_port:
            raise PolicyDenied("Tools may not call JARVIS's own control interface.")
        if private and not allow_private:
            raise PolicyDenied(f"{parts.hostname} is on this computer or the local network ({private[0]}).")
        return text
