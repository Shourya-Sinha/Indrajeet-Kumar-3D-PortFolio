"""The web server behind the control panel. It listens on this computer only, unless the owner decides otherwise."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import numpy as np
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import ValidationError

from .. import __version__
from ..security.levels import PolicyDenied
from ..tools.base import ToolError
from ..voice.service import BrowserLink
from .auth import Sessions, write_runtime_file

if TYPE_CHECKING:
    from ..runtime import Jarvis

log = logging.getLogger("jarvis.api")
WEB = Path(__file__).resolve().parents[1] / "web"
LOCAL_NAMES = {"localhost", "127.0.0.1", "[::1]", "::1"}
OPEN = {"/api/hello", "/api/session"}  # reachable before pairing

NOT_BUILT = """<!doctype html><meta charset="utf-8"><title>JARVIS Control Center</title>
<body style="font:16px system-ui;background:#0b1117;color:#dbe4ee;max-width:40rem;margin:4rem auto;padding:0 1rem">
<h1 style="font-size:1.4rem">The control panel is not built yet</h1><p>JARVIS itself is running. Build the panel once with Node.js:</p>
<pre style="background:#111a23;padding:1rem;border-radius:8px">cd ui\nnpm ci\nnpm run build</pre><p>Then reload this page.</p>"""


def host_name(value: str) -> str:
    """'127.0.0.1:8765' -> '127.0.0.1'"""
    value = value.strip().lower()
    return value.rsplit(":", 1)[0] if ":" in value and not value.endswith("]") and value.count(":") == 1 else value.split("]:")[0] + "]" if value.startswith("[") and "]:" in value else value


def allowed_host(app: Jarvis, header: str) -> bool:
    """A page elsewhere can point its own name at 127.0.0.1. Such requests carry that name and are refused."""
    name = host_name(header)
    for allowed in (*LOCAL_NAMES, *app.settings.current.server.allowed_hosts):
        allowed = allowed.lower()
        if name == allowed or (allowed.startswith("*.") and name.endswith(allowed[1:])):
            return True
    return False


def same_origin(origin: str | None, host: str) -> bool:
    return origin is None or urlsplit(origin).netloc.lower() == host.lower()


def create_app(jarvis: Jarvis, *, manage: bool = True, host: str = "127.0.0.1", port: int = 0) -> FastAPI:
    """`manage` starts and stops the runtime with the server."""
    sessions = Sessions(jarvis)

    @asynccontextmanager
    async def life(_app: FastAPI) -> AsyncIterator[None]:
        if manage:
            await jarvis.start()
            write_runtime_file(jarvis, sessions, host, port or jarvis.settings.current.server.port)
        yield
        if manage:
            jarvis.paths.runtime_file.unlink(missing_ok=True)
            await jarvis.stop()

    api = FastAPI(title="JARVIS", version=__version__, lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    api.state.jarvis, api.state.sessions = jarvis, sessions
    api.state.shutdown = asyncio.Event()

    @api.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        path = request.url.path
        header = request.headers.get("host", "")
        if not allowed_host(jarvis, header):
            return JSONResponse({"error": "This address is not allowed for the control panel."}, 421)
        if path.startswith("/api/"):
            if not same_origin(request.headers.get("origin"), header):
                return JSONResponse({"error": "Requests from other websites are refused."}, 403)
            if path not in OPEN:
                scheme, _, token = request.headers.get("authorization", "").partition(" ")
                control = scheme == "Control" and sessions.is_control(token)
                if not control and (scheme != "Bearer" or sessions.check(token) is None):
                    return JSONResponse({"error": "Pair this browser first."}, 401)
                request.state.token = token
        response = await call_next(request)
        _headers(response, jarvis, path, header)
        return response

    @api.exception_handler(ToolError)
    @api.exception_handler(ValueError)
    async def _bad(_request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, ValidationError):
            first = exc.errors()[0]
            return JSONResponse({"error": f"{'.'.join(map(str, first['loc']))}: {first['msg']}"}, 400)
        return JSONResponse({"error": jarvis.secrets.redact(str(exc))}, 400)

    @api.exception_handler(PolicyDenied)
    @api.exception_handler(PermissionError)
    async def _denied(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"error": str(exc)}, 403)

    @api.exception_handler(KeyError)
    async def _missing(_request: Request, exc: KeyError) -> JSONResponse:
        return JSONResponse({"error": str(exc.args[0]) if exc.args else "Not found"}, 404)

    @api.exception_handler(Exception)
    async def _broken(request: Request, exc: Exception) -> JSONResponse:
        log.exception("%s %s failed", request.method, request.url.path)
        jarvis.audit.log("error", f"{request.method} {request.url.path} failed", status="failed", error=f"{type(exc).__name__}: {exc}"[:500])
        return JSONResponse({"error": f"Something went wrong inside JARVIS ({type(exc).__name__}). The details are in Activity Logs."}, 500)

    from . import routes

    api.include_router(routes.build(jarvis, sessions, api.state.shutdown), prefix="/api")

    @api.websocket("/api/ws")
    async def live(ws: WebSocket) -> None:
        if not allowed_host(jarvis, ws.headers.get("host", "")) or not same_origin(ws.headers.get("origin"), ws.headers.get("host", "")):
            await ws.close(4403)
            return
        await ws.accept()
        await Live(jarvis, sessions, ws).run()

    @api.get("/{path:path}", include_in_schema=False)
    async def page(path: str) -> Response:
        if path.startswith("api/"):
            return JSONResponse({"error": "There is no such address."}, 404)
        # Judged by the name alone, before the disk is touched: any website can make the browser ask for this address, and
        # on Windows merely looking at \\server\share signs in to that server.
        if all(re.fullmatch(r"\w[\w.-]*", part, re.A) for part in path.split("/")) and (file := WEB / path).is_file():
            return FileResponse(file)
        index = WEB / "index.html"
        return FileResponse(index) if index.is_file() else HTMLResponse(NOT_BUILT)

    return api


def _headers(response: Response, jarvis: Jarvis, path: str, host: str) -> None:
    server = jarvis.settings.current.server
    live = f"ws://{host} wss://{host}" if re.fullmatch(r"[\w.\[\]:-]+", host) else ""  # not every browser counts them as 'self'
    frames = "frame-ancestors *" if server.allow_embedding else "frame-ancestors 'none'"
    response.headers["Content-Security-Policy"] = (
        f"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self' {live}; media-src 'self' blob:; worker-src 'self' blob:; "
        f"manifest-src 'self'; base-uri 'none'; form-action 'none'; {frames}"
    )
    if not server.allow_embedding:
        response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    elif path.startswith("/assets/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    else:
        response.headers["Cache-Control"] = "no-cache"


class Live:
    """One open control panel: events go out, the sound of its microphone may come in."""

    def __init__(self, jarvis: Jarvis, sessions: Sessions, ws: WebSocket) -> None:
        self._app = jarvis
        self._sessions = sessions
        self._ws = ws
        self._out: asyncio.Queue[tuple[str | None, bytes | None]] = asyncio.Queue(3000)
        self._watching = False
        self._link: BrowserLink | None = None
        self._rest = b""

    async def run(self) -> None:
        try:
            async with asyncio.timeout(10):
                hello = json.loads(await self._ws.receive_text())
        except (TimeoutError, ValueError, WebSocketDisconnect, KeyError):
            await self._close(4400)
            return
        if not isinstance(hello, dict) or hello.get("type") != "auth" or self._sessions.check(token := str(hello.get("token", ""))) is None:
            await self._close(4401)
            return
        events = self._app.bus.subscribe()
        missed = self._app.bus.since(int(hello.get("since") or 0)) if hello.get("since") else []
        self._put({"type": "ready", "seq": self._app.bus.last_seq, "complete": missed is not None, "ts": time.time()})
        for event in missed or []:
            self._put(event.as_dict())
        jobs = [asyncio.create_task(self._send()), asyncio.create_task(self._forward(events)), asyncio.create_task(self._receive()), asyncio.create_task(self._sessions.until_ended(token))]
        code = 1000
        try:
            await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            code = 4401 if jobs[-1].done() else 1000  # signed out: the panel shows how to pair again
        finally:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            events.close()
            self._watch(False)
            if self._link:
                self._app.voice.detach(self._link)
            await self._close(code)

    async def _close(self, code: int) -> None:
        try:
            await self._ws.close(code)
        except (RuntimeError, WebSocketDisconnect):
            return  # already closed

    def _put(self, message: dict[str, Any], data: bytes | None = None) -> None:
        text = json.dumps(message, ensure_ascii=False, default=str)
        try:
            self._out.put_nowait((text, None))
            if data is not None:
                self._out.put_nowait((None, data))
        except asyncio.QueueFull:
            return  # a panel that cannot keep up asks again for what it missed

    async def _send(self) -> None:
        while True:
            text, data = await self._out.get()
            if text is not None:
                await self._ws.send_text(text)
            elif data is not None:
                await self._ws.send_bytes(data)

    async def _forward(self, events: Any) -> None:
        async for event in events:
            self._put(event.as_dict())

    def _watch(self, on: bool) -> None:
        if on != self._watching:
            self._watching = on
            self._app.monitor.watchers += 1 if on else -1
            if on:
                self._app.spawn(asyncio.to_thread(lambda: self._app.bus.publish("metrics.sample", **self._app.monitor.sample())), "first sample")

    async def _receive(self) -> None:
        voice = self._app.voice
        while True:
            message = await self._ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            if data := message.get("bytes"):
                self._sound(data)
                continue
            try:
                said = json.loads(message.get("text") or "{}")
            except ValueError:
                continue
            kind = said.get("type")
            if kind == "watch":
                self._watch(bool(said.get("on")))
            elif kind == "audio" and said.get("on") and self._link is None:
                self._link = BrowserLink(self._put)
                voice.attach(self._link)
            elif kind == "audio" and not said.get("on") and self._link:
                voice.detach(self._link)
                self._link = None
            elif kind == "played" and self._link:
                self._link.played(int(said.get("id", 0)))
            elif kind == "ping":
                self._put({"type": "pong", "ts": time.time()})

    def _sound(self, data: bytes) -> None:
        """16 kHz mono int16 from the panel, cut into the block size the voice pipeline works with."""
        if self._link is None or len(data) > 64_000:
            return
        self._rest += data
        size = 1280 * 2
        while len(self._rest) >= size:
            block, self._rest = self._rest[:size], self._rest[size:]
            self._app.voice.push(np.frombuffer(block, dtype="<i2").copy())
