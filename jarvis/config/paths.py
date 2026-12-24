"""Where JARVIS keeps its data. Everything lives in one folder so it is easy to back up or delete."""

from __future__ import annotations

import os
import sys
from importlib import resources
from pathlib import Path


def default_home() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Jarvis"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Jarvis"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "jarvis"


class Paths:
    def __init__(self, home: str | Path | None = None) -> None:
        self.home = Path(home or os.environ.get("JARVIS_HOME") or default_home()).expanduser().resolve()

    @property
    def db(self) -> Path:
        return self.home / "jarvis.db"

    @property
    def settings(self) -> Path:
        return self.home / "settings.json"

    @property
    def models(self) -> Path:
        return self.home / "models"

    @property
    def captures(self) -> Path:
        return self.home / "captures"

    @property
    def backups(self) -> Path:
        return self.home / "backups"

    @property
    def logs(self) -> Path:
        return self.home / "logs"

    @property
    def browser_profile(self) -> Path:
        return self.home / "browser-profile"

    @property
    def yara_rules(self) -> Path:
        return self.home / "yara-rules"

    @property
    def runtime_file(self) -> Path:
        """Port and process id of the running instance, used by `jarvis stop` and the launcher."""
        return self.home / "runtime.json"

    def ensure(self) -> Paths:
        for path in (self.home, self.models, self.captures, self.backups, self.logs, self.yara_rules):
            path.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            self.home.chmod(0o700)
        return self


def data_file(name: str) -> Path:
    """A read-only data file shipped inside the package."""
    return Path(str(resources.files("jarvis") / "data" / name))
