"""Builds and owns every component. There is one runtime per process and one per data folder."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from .agents.orchestrator import Orchestrator
from .automation.service import Automation
from .coding.changes import ChangeService
from .coding.projects import ProjectService
from .config.paths import Paths
from .config.secrets import SecretStore
from .config.settings import SettingsStore
from .core import hardware
from .core.audit import AuditLog
from .core.db import Database
from .core.estop import EmergencyStop
from .core.events import EventBus
from .core.metrics import Metrics
from .core.process import ProcessRunner
from .desktop.service import Desktop
from .memory.documents import DocumentIndex
from .memory.store import MemoryStore
from .providers.manager import ModelManager
from .providers.router import ModelRouter
from .research.browser import Browser
from .research.service import SEARCH_KEYS, Research
from .seclab.service import SecurityLab
from .security.paths import PathPolicy
from .security.permissions import PermissionEngine, Requester
from .security.urls import UrlPolicy
from .tools import (
    automation,
    coding,
    control,
    desktop,
    everyday,
    files,
    memory,
    security,
    system,
    terminal,
    web,
)
from .tools.base import ToolRegistry
from .tools.executor import ToolExecutor
from .voice.service import VoiceService

log = logging.getLogger("jarvis")


class Jarvis:
    def __init__(self, home: str | Path | None = None, *, detect_hardware: bool = True) -> None:
        self.paths = Paths(home).ensure()
        self.settings = SettingsStore(self.paths.settings)
        self.secrets = SecretStore(self.paths.home)
        self.db = Database(self.paths.db)
        self.bus = EventBus()
        self.metrics = Metrics(self.db)
        self.audit = AuditLog(self.db, self.bus, self.secrets.redact)
        self.estop = EmergencyStop(self.bus, self.audit)
        self.processes = ProcessRunner()
        self.estop.on_trigger(self.processes.kill_all)
        self.permissions = PermissionEngine(lambda: self.settings.current, self.db, self.bus, self.audit, self.estop, self.secrets.redact)
        self.path_policy = PathPolicy(lambda: self.settings.current, self.paths.home)
        self.url_policy = UrlPolicy(self.settings.current.server.port)
        self.hardware: dict[str, Any] = hardware.detect() if detect_hardware else {}
        self.monitor = hardware.SystemMonitor(self)
        self.loop: asyncio.AbstractEventLoop | None = None
        self._tasks: set[asyncio.Task] = set()

        self.router = ModelRouter(self)
        self.models = ModelManager(self)
        self.memory = MemoryStore(self)
        self.documents = DocumentIndex(self)
        self.projects = ProjectService(self)
        self.changes = ChangeService(self)
        self.security = SecurityLab(self)
        self.research = Research(self)
        self.browser = Browser(self)
        self.desktop = Desktop(self)
        self.look_cache: dict[str, tuple[float, str]] = {}  # answers about screenshots, by picture and question
        self.tools = ToolRegistry()
        self.executor = ToolExecutor(self)
        for module in (files, terminal, system, everyday, desktop, memory, coding, security, web, automation, control):
            self.tools.add(*module.tools())
        self.orchestrator = Orchestrator(self)
        self.automation = Automation(self)
        self.voice = VoiceService(self)

    @staticmethod
    def owner() -> Requester:
        """The owner acting directly in the authenticated control panel."""
        return Requester("owner", "ui")

    def active_project_path(self) -> Path | None:
        project_id = self.settings.current.active_project
        row = self.db.one("SELECT path FROM projects WHERE id=?", (project_id,)) if project_id else None
        if row and self.path_policy.allowed(row["path"]):
            return Path(row["path"])
        return None

    def notify(self, title: str, text: str, *, speak: bool = True, alarm: bool = False) -> None:
        """Tells the owner something they did not just ask for: in the panel, on the desktop, and by voice."""
        self.bus.publish("notification", title=title, text=text, alarm=alarm)
        if alarm:
            self.voice.chime()  # an alarm rings even when spoken answers are off
        self.audit.log("notice", title, target=text[:300])
        if self.settings.current.ui.desktop_notices and sys.platform == "win32" and self.loop:
            self.spawn(self._toast(title, text), "desktop notice")
        if speak and self.settings.current.voice.speak_replies != "never" and self.settings.current.voice.mode != "off":
            self.voice.say(text)

    async def _warm_up(self) -> None:
        """Loads the local model that would answer first, so the first answer does not wait for it."""
        from .providers.types import ProviderError

        chain = self.router.chain("chat", local_only=True)
        if not chain:
            return
        try:
            await self.models.load_local(chain[0][1].id)
        except (ProviderError, KeyError) as exc:
            log.info("the local model was not loaded in advance: %s", exc)

    async def _toast(self, title: str, text: str) -> None:
        from .desktop.winsys import toast

        if problem := await toast(self.processes, title, text):
            log.info("Windows showed no notification: %s", problem)

    def spawn(self, coro: Any, name: str = "") -> asyncio.Task:
        """Background task that is kept alive, logged on failure and cancelled on shutdown."""
        task = asyncio.get_running_loop().create_task(coro, name=name or None)
        self._tasks.add(task)

        def done(t: asyncio.Task) -> None:
            self._tasks.discard(t)
            if not t.cancelled() and (exc := t.exception()):
                log.error("background task %s failed", t.get_name(), exc_info=exc)
                self.audit.log("error", f"background task {t.get_name()} failed", status="failed", error=f"{type(exc).__name__}: {exc}")

        task.add_done_callback(done)
        return task

    async def _upkeep(self) -> None:
        """Hourly housekeeping: retention, expired captures, old logs."""
        while True:
            try:
                self.memory.apply_retention()
                cutoff = time.time() - self.settings.current.retention.captures_minutes * 60
                for capture in self.paths.captures.iterdir():
                    if capture.stat().st_mtime < cutoff:
                        capture.unlink(missing_ok=True)
            except (OSError, sqlite3.Error) as exc:  # a file in use must not end the housekeeping for good
                log.warning("housekeeping was not finished: %s", exc)
            await asyncio.sleep(3600 if self.settings.current.retention.captures_minutes >= 60 else 300)

    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.bus.bind(self.loop)
        self.db.nothing_runs()
        await asyncio.to_thread(self.secrets.learn, [*(f"provider:{p.id}" for p in self.settings.current.providers), *SEARCH_KEYS])
        if sys.platform == "win32":
            from .desktop.windows import make_dpi_aware

            make_dpi_aware()  # before this process creates any window
        self.spawn(self.monitor.run(), "system monitor")
        self.spawn(self.router.look_at_local(), "local models")
        self.spawn(self._upkeep(), "upkeep")
        await self.voice.start()
        self.spawn(self.automation.clock(), "workflow clock")
        if self.settings.current.performance.warm_up_local:
            self.spawn(self._warm_up(), "warm-up")
        self.audit.log("system", "JARVIS started")

    async def stop(self) -> None:
        await self.voice.stop()
        self.automation.cancel_all()
        self.orchestrator.cancel_all()
        self.executor.cancel_all()
        self.permissions.cancel_pending()
        for task in tuple(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.browser.close()
        self.processes.kill_all()
        self.desktop.close()
        await self.router.close()
        self.audit.log("system", "JARVIS stopped")
        self.db.close()
