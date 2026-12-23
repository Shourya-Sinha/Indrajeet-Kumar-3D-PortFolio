"""Backup and restore of everything except credentials."""

from __future__ import annotations

import json
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import __version__

if TYPE_CHECKING:
    from ..runtime import Jarvis


def create(app: Jarvis) -> Path:
    name = f"jarvis-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    target = app.paths.backups / name
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "jarvis.db"
        app.db.backup_to(copy)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(copy, "jarvis.db")
            archive.write(app.paths.settings, "settings.json")
            archive.writestr("manifest.json", json.dumps({"format": "jarvis-backup", "version": __version__, "created_at": time.time(), "note": "API keys are not included"}))
    app.audit.log("system", "backup created", actor="owner", target=name)
    return target


def listing(app: Jarvis) -> list[dict[str, Any]]:
    files = sorted(app.paths.backups.glob("jarvis-*.zip"), reverse=True)
    return [{"name": f.name, "size": f.stat().st_size, "created_at": f.stat().st_mtime} for f in files]


def restore(app: Jarvis, name: str) -> None:
    """Restore a backup. The current state is backed up first, so this can be reversed."""
    source = app.paths.backups / Path(name).name
    if not source.is_file():
        raise KeyError("there is no backup with that name")
    with zipfile.ZipFile(source) as archive, tempfile.TemporaryDirectory() as tmp:
        names = set(archive.namelist())
        if not {"jarvis.db", "settings.json", "manifest.json"} <= names:
            raise ValueError("this file is not a JARVIS backup")
        with archive.open("jarvis.db") as src, open(Path(tmp) / "jarvis.db", "wb") as dst:
            shutil.copyfileobj(src, dst)
        settings = json.loads(archive.read("settings.json"))
        create(app)
        paired = app.db.query("SELECT * FROM sessions")
        app.db.restore_from(Path(tmp) / "jarvis.db")
        app.db.execute("DELETE FROM sessions")  # a browser that was signed out since then stays signed out
        for browser in paired:
            app.db.insert("sessions", browser)
        app.db.nothing_runs()
        app.settings.replace(settings)
    app.audit.log("system", "backup restored", actor="owner", target=source.name)
