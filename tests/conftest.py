"""Shared fixtures. Every test runs against a throwaway data folder and mock providers."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ["JARVIS_SECRETS"] = "file"  # never touch the real credential store from tests


@pytest.fixture
def core(tmp_path):
    """The building blocks below the runtime: settings, database, events, audit, stop, permissions."""
    from jarvis.config.paths import Paths
    from jarvis.config.secrets import SecretStore
    from jarvis.config.settings import SettingsStore
    from jarvis.core.audit import AuditLog
    from jarvis.core.db import Database
    from jarvis.core.estop import EmergencyStop
    from jarvis.core.events import EventBus
    from jarvis.security.permissions import PermissionEngine

    paths = Paths(tmp_path / "jarvis-home").ensure()
    settings = SettingsStore(paths.settings)
    secrets = SecretStore(paths.home, "file")
    db = Database(paths.db)
    bus = EventBus()
    audit = AuditLog(db, bus, secrets.redact)
    estop = EmergencyStop(bus, audit)
    engine = PermissionEngine(lambda: settings.current, db, bus, audit, estop)
    yield SimpleNamespace(paths=paths, settings=settings, secrets=secrets, db=db, bus=bus, audit=audit, estop=estop, permissions=engine)
    db.close()


@pytest.fixture
async def app(tmp_path):
    """A complete runtime with one writable folder, no network and no real models."""
    from jarvis.runtime import Jarvis

    work = tmp_path / "work"
    work.mkdir()
    jarvis = Jarvis(tmp_path / "jarvis-home", detect_hardware=False)
    jarvis.settings.update({"files": {"roots": [{"path": str(work), "access": "write"}]}})
    jarvis.work = work
    await jarvis.start()
    yield jarvis
    await jarvis.stop()


@pytest.fixture
def approve(app):
    """Answers approval requests in the background, like the owner pressing a button."""
    import asyncio

    tasks = []

    def start(yes=True, scope="once"):
        async def loop():
            while True:
                for request in app.permissions.pending():
                    try:
                        app.permissions.resolve(request["id"], yes, scope, request["confirm_phrase"])
                    except (KeyError, PermissionError):
                        continue
                await asyncio.sleep(0.005)

        tasks.append(asyncio.get_running_loop().create_task(loop()))

    yield start
    for task in tasks:
        task.cancel()
