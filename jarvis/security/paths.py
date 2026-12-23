"""File access policy: authorized folders, protected files, and resolution of links and odd paths."""

from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Callable
from pathlib import Path

from ..config.settings import Settings
from .levels import PolicyDenied

_WIN_DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def _norm(path: Path | str) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def is_within(path: Path, root: Path) -> bool:
    try:
        return os.path.commonpath([_norm(path), _norm(root)]) == _norm(root)
    except ValueError:  # different drives
        return False


def is_network_path(raw: str) -> bool:
    """\\\\server\\share in any spelling. Merely looking at such a path makes Windows sign in to that server,
    so it has to be recognized from the text alone."""
    text = raw.strip().strip("\"'").replace("/", "\\")
    if text.startswith(("\\\\?\\", "\\\\.\\")):  # \\?\C:\... is local, \\?\UNC\server is not
        return not re.match(r"[a-zA-Z]:", text[4:])
    return text.startswith("\\\\")


class PathPolicy:
    def __init__(self, settings: Callable[[], Settings], protected: Path) -> None:
        self._settings = settings
        self._protected = protected

    def roots(self) -> list[tuple[Path, str]]:
        out = []
        for root in self._settings().files.roots:
            try:
                out.append((Path(root.path).expanduser().resolve(), root.access))
            except OSError:
                continue
        return out

    def default_dir(self) -> Path | None:
        writable = [p for p, access in self.roots() if access == "write" and p.is_dir()]
        readable = [p for p, _ in self.roots() if p.is_dir()]
        return (writable or readable or [None])[0]

    def is_sensitive(self, path: str) -> bool:
        """Matches the owner's protected patterns against a path, without touching the disk."""
        parts = [p.rstrip(". ") or p for p in re.split(r"[\\/]+", path.lower().strip("\"'")) if p]  # Windows ignores dots and spaces at the end of a name
        for pattern in self._settings().files.deny_patterns:
            wanted = [p for p in pattern.lower().split("/") if p]
            for start in range(0, len(parts) - len(wanted) + 1):
                if all(fnmatch.fnmatchcase(parts[start + i], w) for i, w in enumerate(wanted)):
                    return True
        return False

    def resolve(self, raw: str, base: Path | None = None) -> Path:
        text = raw.strip().strip('"')
        if not text or "\x00" in text:
            raise PolicyDenied("The path is empty or not valid.")
        if is_network_path(text) and not self._known_share(text):
            raise PolicyDenied("Network folders are only opened when you authorized them in Settings > Files.")
        if os.name == "nt":
            if ":" in text[2:] and not text.startswith("\\\\?\\"):
                raise PolicyDenied("Alternate data streams are not allowed.")
            if any(part.split(".")[0].lower() in _WIN_DEVICES for part in re.split(r"[\\/]+", text)):
                raise PolicyDenied("Windows device names are not allowed.")
        try:
            path = Path(os.path.expandvars(text)).expanduser()  # fails for ~somebody who does not exist
            if not path.is_absolute():
                path = (base or self.default_dir() or Path.home()) / path
            return path.resolve()
        except (OSError, RuntimeError) as exc:
            raise PolicyDenied(f"The path cannot be resolved: {exc}") from exc

    def _known_share(self, text: str) -> bool:
        """Compared as text on purpose: resolving the path would already contact the server."""
        wanted = [p for p in re.split(r"[\\/]+", text.lower()) if p not in ("", "?", ".", "unc")][:2]
        for root in self._settings().files.roots:
            if is_network_path(root.path):
                known = [p for p in re.split(r"[\\/]+", root.path.lower()) if p not in ("", "?", ".", "unc")][:2]
                if len(wanted) == 2 and wanted == known:
                    return True
        return False

    def check(self, raw: str, mode: str = "read", base: Path | None = None) -> Path:
        path = self.resolve(raw, base)
        if is_within(path, self._protected):
            raise PolicyDenied("JARVIS's own data folder is off limits to tools.")
        roots = self.roots()
        matches = [access for root, access in roots if is_within(path, root)]
        if not matches:
            if not roots:
                raise PolicyDenied("No folders are authorized yet. Add one in Settings > Files.")
            raise PolicyDenied(f"{path} is outside the folders you authorized. Add its folder in Settings > Files.")
        if mode == "write" and "write" not in matches:
            raise PolicyDenied(f"{path} is in a folder authorized for reading only.")
        if self.is_sensitive(str(path)):
            raise PolicyDenied(f"{path.name} matches a protected pattern (credentials and keys are never opened).")
        return path

    def allowed(self, raw: str, mode: str = "read", base: Path | None = None) -> bool:
        try:
            self.check(raw, mode, base)
            return True
        except PolicyDenied:
            return False
