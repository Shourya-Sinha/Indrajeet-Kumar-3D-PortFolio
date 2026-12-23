"""Shared fixtures. Every test runs against a throwaway data folder and mock providers."""

from __future__ import annotations

import asyncio
import functools
import inspect
import os
import sys
from types import SimpleNamespace

import pytest

os.environ["JARVIS_SECRETS"] = "file"  # never touch the real credential store from tests
LIMIT_S = 120  # for one test; live tests with real programs take longer and have limits of their own


def limited(function):
    """A test that waits for something that never comes fails at that line, instead of holding up all others."""

    @functools.wraps(function)
    async def run(*args, **kwargs):
        async with asyncio.timeout(LIMIT_S):
            return await function(*args, **kwargs)

    return run


def pytest_collection_modifyitems(items):
    """Tests that need special equipment say so and are skipped, never silently passed."""
    needs = {
        "live_desktop": (sys.platform == "win32" and os.environ.get("JARVIS_LIVE_DESKTOP") == "1", "needs a Windows desktop and JARVIS_LIVE_DESKTOP=1"),
        "live_services": (os.environ.get("JARVIS_LIVE_SCANNERS") == "1", "needs the internet and JARVIS_LIVE_SCANNERS=1"),
        "live_scanners": (os.environ.get("JARVIS_LIVE_SCANNERS") == "1", "needs the scanners, the internet and JARVIS_LIVE_SCANNERS=1"),
        "live_speech": (bool(os.environ.get("JARVIS_LIVE_SPEECH")), "needs the internet and JARVIS_LIVE_SPEECH=<folder for models>"),
        "live_ollama": (os.environ.get("JARVIS_LIVE_OLLAMA") == "1", "needs a running Ollama, 8 GB of downloads and JARVIS_LIVE_OLLAMA=1"),
        "live_stacks": (bool(os.environ.get("JARVIS_LIVE_STACKS")), "needs the internet, the tools of each language and JARVIS_LIVE_STACKS=1, or =some for those that are there"),
        "speech_models": (bool(os.environ.get("JARVIS_SPEECH_MODELS")), "needs JARVIS_SPEECH_MODELS=<folder with models>"),
    }
    for item in items:
        for marker, (present, why) in needs.items():
            if item.get_closest_marker(marker) and not present:
                item.add_marker(pytest.mark.skip(reason=why))
        if inspect.iscoroutinefunction(getattr(item, "obj", None)) and not any(item.get_closest_marker(m) for m in needs):
            item.obj = limited(item.obj)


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
    engine = PermissionEngine(lambda: settings.current, db, bus, audit, estop, secrets.redact)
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


@pytest.fixture(scope="session")
def _mock_server():
    from .mock_providers import MockProviders

    server = MockProviders().start()
    yield server
    server.stop()


@pytest.fixture
def mock(_mock_server):
    _mock_server.reset()
    return _mock_server


@pytest.fixture
def fleet(app, mock):
    """Two cloud providers and a local one, all mocked: gemini -> groq-like -> ollama."""
    for pid in ("gem", "fast"):
        app.secrets.set(f"provider:{pid}", "good-key-123456")
    both = ["chat", "coding", "security", "reasoning", "router"]
    app.settings.update({
        "routing": {"backoff_base_s": 0.01, "backoff_max_s": 0.1, "inline_wait_s": 0.2},
        "performance": {"min_free_ram_mb": 0},
        "providers": [
            {"id": "gem", "name": "Gem", "kind": "gemini", "base_url": f"{mock.url}/gemini", "tier": "free", "priority": 100, "quota_reset": "pacific"},
            {"id": "fast", "name": "Fast", "kind": "openai", "base_url": f"{mock.url}/fast/v1", "tier": "free", "priority": 200},
            {"id": "ollama", "name": "Ollama", "kind": "ollama", "base_url": f"{mock.url}/ollama", "locality": "local", "tier": "local", "priority": 900, "needs_key": False},
        ],
        "models": [
            {"id": "gem/g1", "provider": "gem", "model": "g1", "label": "Gem One", "roles": [*both, "vision"], "priority": 100, "vision": True, "timeout_s": 5},
            {"id": "fast/f1", "provider": "fast", "model": "f1", "label": "Fast One", "roles": both, "priority": 200, "timeout_s": 5},
            {"id": "ollama/qwen-test:4b", "provider": "ollama", "model": "qwen-test:4b", "label": "Local", "roles": both, "priority": 900, "timeout_s": 5},
        ],
    })  # fmt: skip
    return mock
