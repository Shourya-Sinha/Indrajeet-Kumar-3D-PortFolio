"""Checks of running systems: what a website reveals to any visitor, open ports, and programs that listen here."""

from __future__ import annotations

import asyncio
import re
import socket
import ssl
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
import psutil

from ..core.net import guarded_client, read_limited
from ..tools.base import ToolError
from .rules import Finding

CWE = "https://cwe.mitre.org/data/definitions/{}.html"
COMMON_PORTS = (
    21, 22, 23, 25, 53, 80, 81, 88, 110, 111, 135, 139, 143, 389, 443, 445, 465, 514, 515, 587, 631, 636, 873, 902, 993, 995, 1080, 1433, 1521, 1723, 1883, 2049, 2181, 2375, 2376, 2379, 3000, 3001, 3128, 3268, 3306, 3389,
    4000, 4200, 4369, 4444, 5000, 5001, 5060, 5173, 5432, 5601, 5672, 5900, 5984, 5985, 5986, 6000, 6379, 6443, 7001, 7474, 8000, 8001, 8008, 8080, 8081, 8086, 8088, 8090, 8443, 8500, 8545, 8761, 8765, 8888, 9000, 9042, 9090, 9092,
    9100, 9200, 9300, 9418, 9443, 10000, 10250, 11211, 11434, 15672, 25565, 27017, 27018, 32400, 50000, 61616,
)  # fmt: skip
# Services that should not be reachable from other computers without a very good reason.
RISKY = {
    23: ("Telnet", "It sends passwords unencrypted. Use SSH."), 445: ("Windows file sharing", "Never open it to the internet; at home it is normal."), 2375: ("Docker control without login", "Whoever reaches it controls the computer. Bind it to 127.0.0.1."),
    3306: ("MySQL", "Bind it to 127.0.0.1 or allow single addresses."), 3389: ("Remote desktop", "Reach it through a VPN only."), 5432: ("PostgreSQL", "Bind it to 127.0.0.1 or allow single addresses."), 5900: ("Screen sharing (VNC)", "Reach it through a VPN only."),
    5985: ("Windows remote control", "Switch it off if you do not use it."), 6379: ("Redis", "It often has no password. Bind it to 127.0.0.1."), 9200: ("Elasticsearch", "It often has no password. Bind it to 127.0.0.1."), 10250: ("Kubernetes node", "Allow only the control plane."),
    11211: ("Memcached", "It has no login. Bind it to 127.0.0.1."), 11434: ("Ollama", "It has no login: anyone on the network could use your models. Remove OLLAMA_HOST=0.0.0.0."), 27017: ("MongoDB", "Turn on its login and bind it to 127.0.0.1."),
}  # fmt: skip


def parse_ports(text: str) -> list[int]:
    """'22,80,8000-8010', or empty for the common ones."""
    if not text.strip():
        return list(COMMON_PORTS)
    out: list[int] = []
    for part in text.replace(" ", "").split(","):
        match = re.fullmatch(r"(\d{1,5})(?:-(\d{1,5}))?", part)
        if not match or not 0 < int(match[1]) <= int(match[2] or match[1]) <= 65535:
            raise ToolError(f"'{part}' is not a port or a range of ports.")
        out += range(int(match[1]), int(match[2] or match[1]) + 1)
    if len(out) > 5000:
        raise ToolError("Check at most 5000 ports at once.")
    return sorted(set(out))


async def open_ports(address: str, ports: list[int], *, limit: int = 100, wait: float = 1.2) -> list[int]:
    """Full TCP connections, closed at once. No data is sent."""
    gate, found = asyncio.Semaphore(limit), []

    async def one(port: int) -> None:
        async with gate:
            try:
                async with asyncio.timeout(wait):
                    _, writer = await asyncio.open_connection(address, port)
            except (OSError, TimeoutError):
                return
            found.append(port)
            writer.close()

    await asyncio.gather(*(one(p) for p in ports))
    return sorted(found)


def service_name(port: int) -> str:
    if port in RISKY:
        return RISKY[port][0]
    try:
        return socket.getservbyport(port, "tcp")
    except OSError:
        return ""


def listening() -> list[dict[str, Any]]:
    """Programs on this computer that accept connections, and whether other computers can reach them."""
    out: dict[int, dict[str, Any]] = {}
    for c in psutil.net_connections(kind="tcp"):
        if c.status != psutil.CONN_LISTEN or not c.laddr:
            continue
        local = c.laddr.ip.startswith("127.") or c.laddr.ip == "::1"
        name = ""
        if c.pid:
            try:
                name = psutil.Process(c.pid).name()
            except psutil.Error:
                pass
        entry = out.setdefault(c.laddr.port, {"port": c.laddr.port, "program": name, "pid": c.pid, "network": False, "service": service_name(c.laddr.port)})
        entry["program"] = entry["program"] or name
        entry["network"] = entry["network"] or not local
    return sorted(out.values(), key=lambda e: e["port"])


def exposed(entries: list[dict[str, Any]], where: str) -> list[Finding]:
    out = []
    for e in entries:
        if e["port"] in RISKY and e.get("network", True):
            name, fix = RISKY[e["port"]]
            program = f", program {e['program']}" if e.get("program") else ""
            out.append(Finding(f"port-{e['port']}", f"{name} can be reached over the network", "low" if e["port"] == 445 else "medium", "medium", "network", where, 0, f"Port {e['port']} accepts connections{program}", fix, CWE.format(668), "ports"))
    return out


# -- websites ---------------------------------------------------------------------------------------

_SESSION = re.compile(r"(?i)sess|sid$|^sid|auth|token|jwt|login|remember")


async def look_at_site(url: str, *, own_port: int, private_ok: bool, in_scope: bool) -> tuple[list[Finding], dict[str, Any]]:
    """What a site shows to every visitor: a handful of ordinary requests. Extra paths are tried only in scope."""
    out: list[Finding] = []
    facts: dict[str, Any] = {"url": url, "requests": 0}

    def add(rule: str, title: str, severity: str, evidence: str, fix: str, cwe: int, confidence: str = "high") -> None:
        out.append(Finding(f"web-{rule}", title, severity, confidence, "web", facts.get("final", url), 0, evidence[:300], fix, CWE.format(cwe)))

    async def get(http: httpx.AsyncClient, address: str, **options: Any) -> tuple[httpx.Response, str]:
        facts["requests"] += 1
        async with http.stream("GET", address, **options) as r:
            body, _ = await read_limited(r, 600_000)
            r.extensions["seen_tls"] = _tls_of(r)
            return r, body.decode(r.encoding or "utf-8", "replace")

    def client(verify: bool = True) -> httpx.AsyncClient:
        return guarded_client(own_port, allow_private=lambda _h: private_ok, timeout=15, follow_redirects=True, max_redirects=5, verify=verify)

    async with client() as http:
        try:
            page, body = await get(http, url)
        except httpx.ConnectError as exc:
            if "certificate" not in str(exc).lower():
                raise ToolError(f"{urlsplit(url).hostname} could not be reached: {exc}") from exc
            add("certificate", "The certificate is not valid", "high", str(exc), "Get a valid certificate, for example from Let's Encrypt, for exactly this host name.", 295)
            async with client(verify=False) as open_http:  # nosec: only to read the headers, nothing is sent
                page, body = await get(open_http, url)
        except httpx.HTTPError as exc:
            raise ToolError(f"{urlsplit(url).hostname} did not answer properly ({type(exc).__name__}).") from exc
        final = str(page.url)
        facts.update(final=final, status=page.status_code, server=page.headers.get("server", ""), title=_title(body))
        secure = final.startswith("https://")
        local = private_ok and not in_scope
        head = page.headers

        tls = page.extensions.get("seen_tls") or {}
        if tls:
            facts["tls"] = tls
            days = tls.get("days_left")
            if days is not None and days < 14:
                add("certificate-expiry", f"The certificate ends in {days} days", "high" if days < 3 else "medium", f"Valid until {tls['until']}", "Renew it now and automate the renewal.", 298)
            if tls["version"] in ("TLSv1", "TLSv1.1", "SSLv3"):
                add("old-tls", "The connection uses an outdated version of TLS", "medium", tls["version"], "Offer only TLS 1.2 and 1.3.", 326)
        if not secure and not local:
            add("no-https", "The site is delivered without encryption", "high", final, "Get a certificate and redirect every request to https.", 319)

        policy = head.get("content-security-policy", "")
        html = "html" in head.get("content-type", "") or "<html" in body[:2000].lower()
        if html:
            if not policy:
                add("no-csp", "No Content-Security-Policy", "low", "The header is missing", "Set a policy that lists the sources of your scripts. It limits the damage of injected scripts.", 693)
            elif re.search(r"script-src[^;]*'unsafe-inline'", policy) and "nonce-" not in policy and "sha256-" not in policy:
                add("weak-csp", "The Content-Security-Policy allows inline scripts", "low", policy[:200], "Replace 'unsafe-inline' with nonces or hashes.", 693)
            if "frame-ancestors" not in policy and "x-frame-options" not in head:
                add("framing", "Other sites can show this page in a frame", "low", "Neither frame-ancestors nor X-Frame-Options is set", "Set frame-ancestors 'self' in the Content-Security-Policy.", 1021)
            if head.get("x-content-type-options", "").lower() != "nosniff":
                add("sniffing", "Browsers may guess file types", "info", "X-Content-Type-Options is missing", "Set X-Content-Type-Options: nosniff.", 693)
            if secure and (mixed := re.search(r"""(?:src|action)\s*=\s*["'](http://[^"']+)""", body)):
                add("mixed-content", "The page loads parts without encryption", "medium", mixed[1], "Load everything over https.", 319)
            if re.search(r"""<form[^>]+action\s*=\s*["']http://""", body, re.I) and re.search(r"type\s*=\s*[\"']password", body, re.I):
                add("password-plain", "A password form sends without encryption", "high", "form with action http://", "Send the form to an https address.", 319)
        if secure and not local and "strict-transport-security" not in head:
            add("no-hsts", "Browsers are not told to always use encryption", "low", "Strict-Transport-Security is missing", "Set Strict-Transport-Security: max-age=31536000 after checking that every part works over https.", 319)
        for name in ("server", "x-powered-by", "x-aspnet-version"):
            if re.search(r"\d+\.\d+", head.get(name, "")):
                add("version", "The server names its exact version", "info", f"{name}: {head[name]}", "Hide the version. Above all, keep the software up to date.", 200)
        for raw in head.get_list("set-cookie"):
            name, flags = raw.split("=", 1)[0].strip(), raw.lower()
            important = bool(_SESSION.search(name))
            missing = [f for f, on in (("Secure", "; secure" in flags or not secure), ("HttpOnly", "; httponly" in flags or not important), ("SameSite", "samesite" in flags)) if not on]
            if missing:
                add(f"cookie-{re.sub(r'[^a-z0-9]+', '-', name.lower())[:40]}", f"Cookie {name} lacks {', '.join(missing)}", "medium" if important and "HttpOnly" in missing else "low", f"{name}=...", f"Set {', '.join(missing)} for this cookie.", 1004)

        try:
            answer, _ = await get(http, final, headers={"Origin": "https://jarvis-check.example"})
            allowed, credentials = answer.headers.get("access-control-allow-origin", ""), answer.headers.get("access-control-allow-credentials", "").lower() == "true"
            if allowed == "https://jarvis-check.example":
                add("cors-reflect", "Any website may read answers of this site" + (" with the visitor's login" if credentials else ""), "high" if credentials else "medium", f"Access-Control-Allow-Origin repeats a foreign origin{', credentials allowed' if credentials else ''}", "Compare the origin with a fixed list.", 942)
        except httpx.HTTPError:
            pass
        parts = urlsplit(final)
        if secure and not local and parts.port in (None, 443):
            try:
                async with guarded_client(own_port, allow_private=lambda _h: private_ok, timeout=8) as plain:
                    first, _ = await get(plain, f"http://{parts.hostname}/")
                facts["http_redirects"] = first.headers.get("location", "").startswith("https://")
                if not facts["http_redirects"]:
                    add("no-redirect", "The unencrypted address does not lead to the encrypted one", "medium", f"http://{parts.hostname}/ answers with {first.status_code}", "Redirect http to https with status 301 or 308.", 319)
            except httpx.HTTPError:
                facts["http_redirects"] = None  # nothing listens on port 80, which is fine
        if in_scope or private_ok:
            await _exposed_files(http, final, get, add)
    return out, facts


_FILES = (
    ("/.git/HEAD", r"^ref: refs/|^[0-9a-f]{40}\s*$", "The Git repository can be downloaded", "critical", "Block /.git on the web server. Treat every secret in the history as known.", 538),
    ("/.env", r"(?m)^[A-Z][A-Z0-9_]{2,}\s*=", "The file with the secrets is public", "critical", "Move it out of the web folder and replace every key in it.", 538),
    ("/actuator/env", r'"propertySources"', "Spring settings are public", "high", "Expose only health and info.", 200),
    ("/server-status", r"Apache Server Status", "The server status page is public", "medium", "Allow it from this computer only.", 200),
    ("/phpinfo.php", r"<title>phpinfo\(\)|PHP Version", "phpinfo is public", "medium", "Delete the file.", 200),
    ("/.DS_Store", r"^\x00\x00\x00\x01Bud1", "A file with folder contents is public", "low", "Delete it and block files that begin with a dot.", 538),
)


async def _exposed_files(http: httpx.AsyncClient, base: str, get: Any, add: Any) -> None:
    """Judged by content, not by status: many sites answer every address with the same page."""
    for path, sign, title, severity, fix, cwe in _FILES:
        try:
            answer, body = await get(http, urljoin(base, path))
        except httpx.HTTPError:
            continue
        if answer.status_code == 200 and re.search(sign, body[:4000]) and "<html" not in body[:300].lower().replace("phpinfo", ""):
            add(f"file{re.sub(r'[^a-z]+', '-', path.lower())}", title, severity, f"{path} answers with its real content", fix, cwe)
        elif path == "/phpinfo.php" and answer.status_code == 200 and re.search(sign, body[:4000]):
            add("file-phpinfo", title, severity, f"{path} answers with its real content", fix, cwe)


def _title(body: str) -> str:
    match = re.search(r"<title[^>]*>([^<]{0,200})", body, re.I)
    return " ".join(match[1].split()) if match else ""


def _tls_of(response: httpx.Response) -> dict[str, Any]:
    stream = response.extensions.get("network_stream")
    conn = stream.get_extra_info("ssl_object") if stream else None
    if conn is None:
        return {}
    cert = conn.getpeercert() or {}
    info: dict[str, Any] = {"version": conn.version(), "cipher": (conn.cipher() or [""])[0]}
    if until := cert.get("notAfter"):
        ends = ssl.cert_time_to_seconds(until)
        info.update(until=datetime.fromtimestamp(ends, UTC).strftime("%Y-%m-%d"), days_left=int((ends - time.time()) // 86400))
        info["issuer"] = next((v for part in cert.get("issuer", ()) for k, v in part if k == "organizationName"), "")
    return info
