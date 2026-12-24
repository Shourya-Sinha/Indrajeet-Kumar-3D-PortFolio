"""Provider-neutral conversation types and errors.

The conversation is always kept in this form. That is what lets a run change provider in the
middle of a multi-step task without losing its state.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from ..tools.base import Image

ErrorKind = Literal[
    "quota", "credit", "rate_limit", "auth", "permission", "network", "timeout", "model", "context", "request", "server", "blocked", "empty",
    "resource",
]  # fmt: skip
RETRYABLE: frozenset[str] = frozenset({"rate_limit", "network", "timeout", "server", "empty"})


class ProviderError(Exception):
    def __init__(
        self, kind: ErrorKind, message: str, *, status: int | None = None, retry_after: float | None = None, scope: Literal["model", "provider"] = "model"
    ) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind
        self.message = message
        self.status = status
        self.retry_after = retry_after
        self.scope = scope


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]
    meta: dict[str, Any] = field(default_factory=dict)  # data one provider needs back, tagged with its model


@dataclass(slots=True)
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    call_id: str = ""
    tool_name: str = ""
    images: list[Image] = field(default_factory=list)
    private: str = ""  # label of private data in this message; empty when there is none
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ToolSpec:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass(slots=True)
class ChatRequest:
    messages: list[Message]
    tools: list[ToolSpec] = field(default_factory=list)
    max_output: int | None = None
    temperature: float | None = None
    think: bool | None = None  # None leaves it to the model's own setting


@dataclass(slots=True)
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0
    load_ms: float | None = None
    tokens_per_s: float | None = None
    estimated: bool = False


@dataclass(slots=True)
class Delta:
    text: str


@dataclass(slots=True)
class Thinking:
    text: str


@dataclass(slots=True)
class Call:
    call: ToolCall


@dataclass(slots=True)
class Done:
    usage: Usage
    finish: str = "stop"
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Reset:
    """Text sent so far is void: the provider failed mid-answer and another one starts over."""

    reason: str


@dataclass(slots=True)
class Using:
    provider: str
    model: str
    model_id: str
    label: str
    locality: str
    switched_from: str = ""
    reason: str = ""


Event = Delta | Thinking | Call | Done | Reset | Using
Stream = AsyncIterator[Event]


@dataclass(slots=True)
class RemoteModel:
    id: str
    label: str = ""
    context: int | None = None
    max_output: int | None = None
    tools: bool | None = None
    vision: bool | None = None
    size_bytes: int | None = None
    free: bool | None = None
    detail: dict[str, Any] = field(default_factory=dict)


def estimate_tokens(text: str) -> int:
    """Rough count used only for trimming. Hindi script needs far more tokens per letter."""
    ascii_chars = sum(1 for c in text if c < "\x80")
    return int(ascii_chars / 3.6 + (len(text) - ascii_chars) * 0.9) + 1


def message_tokens(m: Message) -> int:
    calls = sum(estimate_tokens(str(c.args)) + estimate_tokens(c.name) + 8 for c in m.tool_calls)
    return estimate_tokens(m.text) + calls + len(m.images) * 1000 + 6


def shorten(text: str, max_tokens: int) -> str:
    if estimate_tokens(text) <= max_tokens:
        return text
    keep = max(200, int(len(text) * max_tokens / estimate_tokens(text)) - 60)
    return f"{text[: keep * 2 // 3]}\n[... shortened to fit this model ...]\n{text[-keep // 3 :]}"


def fit_messages(messages: list[Message], budget: int) -> list[Message]:
    """Trim to a model's context budget without splitting tool calls from their results."""
    if sum(map(message_tokens, messages)) <= budget:
        return messages
    system = [m for m in messages if m.role == "system"]
    rest = [m for m in messages if m.role != "system"]
    last_user = max((i for i, m in enumerate(rest) if m.role == "user"), default=0)
    older, current = rest[:last_user], rest[last_user:]
    room = budget - sum(map(message_tokens, system))

    # 1. Shorten long tool results of this turn, oldest first.
    current = list(current)
    for share in (0.25, 0.1, 0.04):
        for index, m in enumerate(current):
            if sum(map(message_tokens, current)) <= room:
                break
            if m.role == "tool":
                current[index] = replace(m, text=shorten(m.text, max(80, int(room * share))))
    # 2. If the owner's own text is still too long, cut its middle.
    if current and sum(map(message_tokens, current)) > room:
        spare = room - sum(map(message_tokens, current[1:]))
        current[0] = replace(current[0], text=shorten(current[0].text, max(200, spare)))
    # 3. Add earlier turns from the newest back while they fit. A turn starts at a user message.
    turns: list[list[Message]] = []
    for m in older:
        if m.role == "user" or not turns:
            turns.append([])
        turns[-1].append(m)
    used = sum(map(message_tokens, current))
    kept: list[Message] = []
    for turn in reversed(turns):
        cost = sum(map(message_tokens, turn))
        if used + cost > room:
            break
        kept = turn + kept
        used += cost
    return system + kept + current


def parse_duration(text: str | None) -> float | None:
    """'34s', '2m59.5s', '120ms', '7' -> seconds."""
    if not text:
        return None
    text = text.strip()
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return float(text)
    units = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400}
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", text)
    return sum(float(n) * units[u] for n, u in parts) if parts else None
