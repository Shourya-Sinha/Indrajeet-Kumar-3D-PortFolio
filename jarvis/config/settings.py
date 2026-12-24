"""Versioned settings.

One JSON file holds everything the owner can configure except credentials, which live in the
secret store. Model and provider names appear only in data files and in this owner-editable
file, never in application logic.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .paths import data_file

CONFIG_VERSION = 1

Role = Literal["chat", "router", "coding", "security", "reasoning", "vision", "embedding"]
ROLES: tuple[str, ...] = ("chat", "router", "coding", "security", "reasoning", "vision", "embedding")
Policy = Literal["allow", "ask", "deny"]


class Section(BaseModel):
    # Unknown keys are dropped so a settings file from a newer version still opens.
    model_config = ConfigDict(extra="ignore", validate_assignment=True)


class Owner(Section):
    name: str = "Owner"
    language: Literal["auto", "en", "hi"] = "auto"
    instructions: str = Field("", max_length=8000)
    city: str = Field("", max_length=100)  # for the weather


class Server(Section):
    host: str = "127.0.0.1"
    port: int = Field(8765, ge=1, le=65535)
    allowed_hosts: list[str] = Field(default_factory=list)
    allow_embedding: bool = False


class Routing(Section):
    mode: Literal["auto", "manual"] = "auto"
    local_only: bool = False
    manual_model: str | None = None
    auto_recover: bool = True
    private_data_to_cloud: Policy = "ask"
    llm_router: Literal["auto", "always", "never"] = "auto"
    max_retries: int = Field(2, ge=0, le=5)
    backoff_base_s: float = Field(0.5, ge=0.0, le=10)
    backoff_max_s: float = Field(8.0, ge=0.1, le=60)
    inline_wait_s: float = Field(4.0, ge=0, le=60)
    breaker_threshold: int = Field(3, ge=1, le=20)
    breaker_cooldown_s: float = Field(60.0, ge=1, le=3600)


class ProviderConfig(Section):
    id: str
    name: str
    kind: Literal["ollama", "openai", "anthropic", "gemini"]
    base_url: str
    enabled: bool = True
    locality: Literal["local", "cloud"] = "cloud"
    tier: Literal["free", "trial", "paid", "local"] = "paid"
    priority: int = Field(100, ge=0, le=1000)
    needs_key: bool = True
    preset: str | None = None
    quota_reset: Literal["utc", "pacific", "local"] = "utc"
    quota_path: str = ""  # endpoint where the provider itself reports what is left, if it has one
    daily_request_limit: int | None = Field(None, ge=1)
    daily_token_limit: int | None = Field(None, ge=1)
    headers: dict[str, str] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", v):
            raise ValueError("use lowercase letters, digits, '-' or '_'")
        return v

    @field_validator("base_url")
    @classmethod
    def _url(cls, v: str) -> str:
        if not re.match(r"^https?://", v):
            raise ValueError("must start with http:// or https://")
        return v.rstrip("/")


class ModelConfig(Section):
    id: str
    provider: str
    model: str
    label: str = ""
    enabled: bool = True
    roles: list[Role] = Field(default_factory=lambda: ["chat"])
    priority: int = Field(100, ge=0, le=1000)
    context_budget: int = Field(8192, ge=512, le=2_000_000)
    max_output: int = Field(1024, ge=16, le=200_000)
    temperature: float | None = Field(None, ge=0, le=2)
    timeout_s: float = Field(120.0, ge=1, le=3600)
    tools: Literal["native", "json", "none"] = "native"
    vision: bool = False
    streaming: bool = True
    thinking: Literal["auto", "on", "off"] = "auto"
    daily_request_limit: int | None = Field(None, ge=1)
    daily_token_limit: int | None = Field(None, ge=1)


class RoleConfig(Section):
    # Empty chain means "every enabled model with this role, cloud first, ordered by priority".
    chain: list[str] = Field(default_factory=list)


class Permissions(Section):
    read_only: Policy = "allow"
    normal: Policy = "allow"
    elevated: Policy = "ask"
    critical: Literal["ask", "deny"] = "ask"
    lockdown: bool = False
    untrusted_escalation: Literal["strict", "balanced", "off"] = "balanced"
    approval_timeout_s: float = Field(300.0, ge=5, le=3600)
    grant_minutes: float = Field(30.0, ge=1, le=480)
    overrides: dict[str, Policy] = Field(default_factory=dict)


class FileRoot(Section):
    path: str
    access: Literal["read", "write"] = "read"
    label: str = ""


class Files(Section):
    roots: list[FileRoot] = Field(default_factory=list)
    max_read_kb: int = Field(512, ge=1, le=20_000)
    deny_patterns: list[str] = Field(
        default_factory=lambda: [
            ".env", ".env.*", "!.env.example", "!.env.sample", "!.env.template", "*.pem", "*.key", "*.pfx", "*.p12", "*.p8", "*.ppk", "*.jks", "*.keystore", "*.kdbx", "*.ovpn",
            "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", ".ssh/*", ".aws/*", ".azure/*", ".gnupg/*", ".kube/config", ".docker/config.json", "gcloud/*credentials*", ".config/gh/hosts.yml",
            "client_secret*.json", "service-account*.json", ".git/config", ".git-credentials", ".netrc", ".npmrc", ".pypirc", ".pgpass", ".htpasswd", "wallet.dat",
            "*password*.txt", "*password*.csv", "*password*.xls*", "*password*.docx", "Login Data*", "Web Data*", "Local State", "Cookies", "cookies.sqlite", "logins.json", "key4.db",
        ]
    )


class Terminal(Section):
    enabled: bool = True
    shell: Literal["auto", "powershell", "pwsh", "cmd", "bash"] = "auto"
    default_timeout_s: float = Field(120.0, ge=1, le=3600)
    keep_env: list[str] = Field(default_factory=list)


class Desktop(Section):
    enabled: bool = True
    hands_off: list[str] = Field(
        default_factory=lambda: [
            "keepass", "keepassxc", "1password", "bitwarden", "lastpass", "dashlane", "consent",
            "credentialuibroker", "securityhealthhost", "sechealthui", "mmc", "regedit", "logonui",
        ]
    )
    snapshot_max_age_s: float = Field(20.0, ge=1, le=300)
    move_duration_s: float = Field(0.25, ge=0, le=3)
    corner_failsafe: bool = True
    stop_hotkey: str = "ctrl+alt+x"
    talk_hotkey: str = "ctrl+alt+j"
    camera: bool = False
    battery_alerts: bool = True


class Browser(Section):
    enabled: bool = True
    channel: Literal["auto", "msedge", "chrome", "chromium"] = "auto"
    executable: str = ""
    headless: Literal["auto", "yes", "no"] = "auto"
    allow_private_hosts: bool = False


class Stt(Section):
    engine: Literal["faster-whisper", "openai"] = "faster-whisper"
    model: str = "small"
    language: Literal["auto", "en", "hi"] = "auto"
    device: Literal["auto", "cpu", "cuda"] = "auto"
    provider: str = ""


class Tts(Section):
    engine: Literal["auto", "sapi", "piper", "espeak", "browser", "off"] = "auto"
    voice_en: str = ""
    voice_hi: str = ""
    rate: float = Field(1.0, ge=0.5, le=2.0)
    volume: float = Field(1.0, ge=0.0, le=1.0)


class Voice(Section):
    mode: Literal["off", "push_to_talk", "wake_word", "continuous"] = "push_to_talk"
    audio: Literal["auto", "host", "browser"] = "auto"
    wake_engine: Literal["openwakeword", "transcript"] = "openwakeword"
    wake_model: str = "hey_jarvis_v0.1"
    wake_phrases: list[str] = Field(default_factory=lambda: ["jarvis", "hey jarvis", "जार्विस"])
    wake_threshold: float = Field(0.5, ge=0.05, le=0.99)
    vad_threshold: float = Field(0.5, ge=0.05, le=0.99)
    silence_ms: int = Field(700, ge=200, le=3000)
    max_utterance_s: float = Field(20.0, ge=2, le=120)
    follow_up_s: float = Field(6.0, ge=0, le=60)
    partials: bool = True
    barge_in: bool = True
    speak_replies: Literal["voice", "always", "never"] = "voice"
    input_device: str = ""
    output_device: str = ""
    stt: Stt = Field(default_factory=Stt)
    tts: Tts = Field(default_factory=Tts)


class Memory(Section):
    enabled: bool = True
    auto_summarize: bool = True
    embeddings: bool = True
    max_context_items: int = Field(6, ge=0, le=30)
    max_context_chars: int = Field(2400, ge=0, le=40_000)
    working_ttl_hours: float = Field(24.0, ge=1, le=720)


class Retention(Section):
    conversations_days: int = Field(0, ge=0)  # 0 keeps forever
    audit_days: int = Field(365, ge=0)
    metrics_days: int = Field(30, ge=1)
    captures_minutes: int = Field(30, ge=1)


class Performance(Section):
    max_concurrent_runs: int = Field(3, ge=1, le=10)
    run_deadline_s: float = Field(900.0, ge=30, le=7200)
    max_steps: int = Field(40, ge=1, le=200)  # model calls per request, delegated agents included
    max_tool_calls: int = Field(60, ge=1, le=400)
    max_delegation_depth: int = Field(2, ge=0, le=4)
    ollama_keep_alive: str = "10m"
    warm_up_local: bool = False
    min_free_ram_mb: int = Field(1500, ge=0)


class SecurityLab(Section):
    active_testing: bool = False
    scan_timeout_s: float = Field(600.0, ge=10, le=7200)
    use_osv: bool = True  # send names and versions of dependencies to the address below
    osv_url: str = "https://api.osv.dev"
    online_rules: bool = False
    engines_off: list[str] = Field(default_factory=list)


class Research(Section):
    engine: Literal["auto", "wikipedia", "brave", "tavily", "searxng"] = "auto"
    searxng_url: str = ""
    endpoints: dict[str, str] = Field(default_factory=lambda: {"tavily": "https://api.tavily.com", "brave": "https://api.search.brave.com", "wikipedia": "https://{language}.wikipedia.org"})
    max_sources: int = Field(5, ge=1, le=12)


class Services(Section):
    """Public services behind small everyday tools. Any of them can be replaced by a compatible one."""

    weather: str = "https://api.open-meteo.com"
    places: str = "https://geocoding-api.open-meteo.com"
    speed: str = "https://speed.cloudflare.com"
    youtube: str = "https://www.youtube.com"
    spotify: str = "https://open.spotify.com"


class Ui(Section):
    compact: bool = False
    desktop_notices: bool = True  # Windows notifications for reminders and finished work
    panels: dict[str, list[str]] = Field(default_factory=dict)


class Settings(Section):
    version: int = CONFIG_VERSION
    owner: Owner = Field(default_factory=Owner)
    server: Server = Field(default_factory=Server)
    routing: Routing = Field(default_factory=Routing)
    providers: list[ProviderConfig] = Field(default_factory=list)
    models: list[ModelConfig] = Field(default_factory=list)
    roles: dict[str, RoleConfig] = Field(default_factory=dict)
    permissions: Permissions = Field(default_factory=Permissions)
    files: Files = Field(default_factory=Files)
    terminal: Terminal = Field(default_factory=Terminal)
    desktop: Desktop = Field(default_factory=Desktop)
    browser: Browser = Field(default_factory=Browser)
    voice: Voice = Field(default_factory=Voice)
    memory: Memory = Field(default_factory=Memory)
    retention: Retention = Field(default_factory=Retention)
    performance: Performance = Field(default_factory=Performance)
    security_lab: SecurityLab = Field(default_factory=SecurityLab)
    research: Research = Field(default_factory=Research)
    services: Services = Field(default_factory=Services)
    ui: Ui = Field(default_factory=Ui)
    active_project: str | None = None

    @model_validator(mode="after")
    def _unique(self) -> Settings:
        for label, items in (("provider", self.providers), ("model", self.models)):
            ids = [i.id for i in items]
            dupes = {i for i in ids if ids.count(i) > 1}
            if dupes:
                raise ValueError(f"duplicate {label} id: {', '.join(sorted(dupes))}")
        return self

    def provider(self, provider_id: str) -> ProviderConfig | None:
        return next((p for p in self.providers if p.id == provider_id), None)

    def model(self, model_id: str) -> ModelConfig | None:
        return next((m for m in self.models if m.id == model_id), None)


# version -> function that lifts a raw settings dict from that version to the next one
MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {}


def migrate(raw: dict[str, Any], migrations: dict[int, Callable] | None = None, target: int = CONFIG_VERSION) -> dict:
    steps = MIGRATIONS if migrations is None else migrations
    version = int(raw.get("version", 1))
    while version < target:
        step = steps.get(version)
        if step is None:
            raise ValueError(f"no migration from settings version {version}")
        raw = step(deepcopy(raw))
        version += 1
        raw["version"] = version
    return raw


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Merge nested dicts. Lists and scalars are replaced; a None in the patch sets None."""
    out = dict(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict) and key not in _REPLACE_WHOLE:
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


# Maps whose keys are owner data: a patch replaces them so entries can be removed.
_REPLACE_WHOLE = {"overrides", "headers", "panels"}


def initial_settings() -> dict[str, Any]:
    return json.loads(data_file("defaults.json").read_text(encoding="utf-8"))


class SettingsStore:
    """Loads, validates and saves settings. Every write is atomic and keeps the previous file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._listeners: list[Callable[[Settings, set[str]], None]] = []
        self.recovered_from: str | None = None
        self.current = self._load()

    def _load(self) -> Settings:
        if not self.path.exists():
            settings = Settings.model_validate(initial_settings())
            self._write(settings)
            return settings
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            settings = Settings.model_validate(migrate(raw))
            if raw.get("version") != settings.version:
                self._write(settings)
            return settings
        except (ValueError, OSError) as exc:
            # Keep the unreadable file for the owner, then fall back to the last good copy.
            broken = self.path.with_suffix(".broken.json")
            shutil.copy2(self.path, broken)
            backup = self.path.with_suffix(".previous.json")
            self.recovered_from = f"{type(exc).__name__}: settings.json could not be read; kept as {broken.name}"
            if backup.exists():
                try:
                    settings = Settings.model_validate(migrate(json.loads(backup.read_text(encoding="utf-8"))))
                    self._write(settings, keep_previous=False)
                    return settings
                except ValueError:
                    pass
            settings = Settings.model_validate(initial_settings())
            self._write(settings, keep_previous=False)
            return settings

    def _write(self, settings: Settings, keep_previous: bool = True) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if keep_previous and self.path.exists():
            shutil.copy2(self.path, self.path.with_suffix(".previous.json"))
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".settings-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(settings.model_dump_json(indent=2))
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def on_change(self, listener: Callable[[Settings, set[str]], None]) -> None:
        self._listeners.append(listener)

    def update(self, patch: dict[str, Any]) -> Settings:
        with self._lock:
            before = self.current.model_dump(mode="json")
            merged = deep_merge(before, {k: v for k, v in patch.items() if k != "version"})
            settings = Settings.model_validate(merged)
            after = settings.model_dump(mode="json")
            changed = {k for k in after if after[k] != before.get(k)}
            if changed:
                self._write(settings)
                self.current = settings
        for listener in self._listeners if changed else []:
            listener(self.current, changed)
        return self.current

    def replace(self, raw: dict[str, Any]) -> Settings:
        """Swap in a whole settings document, for example from a backup."""
        settings = Settings.model_validate(migrate(raw))
        with self._lock:
            self._write(settings)
            self.current = settings
        for listener in self._listeners:
            listener(settings, set(Settings.model_fields))
        return settings
