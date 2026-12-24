"""Credential storage.

Windows Credential Manager, macOS Keychain or the Linux Secret Service when one works, otherwise a
file encrypted with a key that only this OS user can read. The API reports whether a credential
exists; it never returns one.
"""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Iterable
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

SERVICE = "jarvis-desktop"


class _Keyring:
    name = "operating system credential store"

    def __init__(self) -> None:
        import keyring

        self._kr = keyring
        if os.name == "posix" and not (os.environ.get("DBUS_SESSION_BUS_ADDRESS") or os.uname().sysname == "Darwin"):
            raise RuntimeError("no desktop keyring in this session")
        probe = "__probe__"
        keyring.set_password(SERVICE, probe, "ok")
        if keyring.get_password(SERVICE, probe) != "ok":
            raise RuntimeError("keyring did not return the stored value")
        keyring.delete_password(SERVICE, probe)

    def get(self, name: str) -> str | None:
        return self._kr.get_password(SERVICE, name)

    def set(self, name: str, value: str) -> None:
        self._kr.set_password(SERVICE, name, value)

    def delete(self, name: str) -> None:
        try:
            self._kr.delete_password(SERVICE, name)
        except self._kr.errors.PasswordDeleteError:
            pass


class _FileVault:
    name = "encrypted file"

    def __init__(self, home: Path) -> None:
        self._key_path = home / "vault.key"
        self._path = home / "vault.bin"
        if not self._key_path.exists():
            self._write_private(self._key_path, Fernet.generate_key())
        self._fernet = Fernet(self._key_path.read_bytes())

    @staticmethod
    def _write_private(path: Path, data: bytes) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)

    def _read(self) -> dict[str, str]:
        if not self._path.exists():
            return {}
        try:
            return json.loads(self._fernet.decrypt(self._path.read_bytes()))
        except InvalidToken as exc:
            raise RuntimeError("the credential vault cannot be decrypted with vault.key") from exc

    def _save(self, data: dict[str, str]) -> None:
        self._write_private(self._path, self._fernet.encrypt(json.dumps(data).encode()))

    def get(self, name: str) -> str | None:
        return self._read().get(name)

    def set(self, name: str, value: str) -> None:
        self._save({**self._read(), name: value})

    def delete(self, name: str) -> None:
        data = self._read()
        if data.pop(name, None) is not None:
            self._save(data)


# Shapes of common credentials, so they can be masked even when JARVIS does not know the value.
TOKEN_PATTERNS = [
    re.compile(p)
    for p in (
        r"\b(?:sk|rk|pk|csk|xai|tvly|nvapi|glpat|sn)-(?:[A-Za-z0-9]+-)*[A-Za-z0-9_-]{20,}",
        r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}",
        r"\bAIza[0-9A-Za-z_-]{30,}",
        r"\bgsk_[A-Za-z0-9]{20,}",
        r"\bgh[pousr]_[A-Za-z0-9]{30,}",
        r"\bgithub_pat_[A-Za-z0-9_]{40,}",
        r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
        r"\bAKIA[0-9A-Z]{16}\b",
        r"\bhf_[A-Za-z]{30,}",
        r"\bnpm_[A-Za-z0-9]{36}\b",
        r"\bpypi-[A-Za-z0-9_-]{50,}",
        r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    )
]


class SecretStore:
    def __init__(self, home: Path, backend: str | None = None) -> None:
        self._lock = threading.RLock()
        self._cache: dict[str, str | None] = {}
        choice = backend or os.environ.get("JARVIS_SECRETS", "auto")
        self._backend: _Keyring | _FileVault
        if choice == "file":
            self._backend = _FileVault(home)
        else:
            try:
                self._backend = _Keyring()
            except Exception:  # any keyring failure means "use the vault"
                self._backend = _FileVault(home)

    @property
    def backend_name(self) -> str:
        return self._backend.name

    def get(self, name: str) -> str | None:
        with self._lock:
            if name not in self._cache:
                self._cache[name] = self._backend.get(name)
            return self._cache[name]

    def has(self, name: str) -> bool:
        return bool(self.get(name))

    def learn(self, names: Iterable[str]) -> None:
        """Reads these credentials once, so that `redact` knows them before anything is written down."""
        for name in names:
            self.get(name)

    def set(self, name: str, value: str) -> None:
        value = value.strip()
        if not value:
            raise ValueError("the credential is empty")
        with self._lock:
            self._backend.set(name, value)
            self._cache[name] = value

    def delete(self, name: str) -> None:
        with self._lock:
            self._backend.delete(name)
            self._cache[name] = None

    def redact(self, text: str) -> str:
        """Mask stored credentials and anything shaped like one."""
        if not text:
            return text
        with self._lock:
            known = [v for v in self._cache.values() if v and len(v) >= 8]
        for value in known:
            text = text.replace(value, "[redacted]")
        for pattern in TOKEN_PATTERNS:
            text = pattern.sub("[redacted]", text)
        return text

    def contains_secret(self, text: str) -> bool:
        return self.redact(text) != text
