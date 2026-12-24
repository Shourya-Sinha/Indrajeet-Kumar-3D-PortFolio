"""Tool definitions: what a tool declares about itself, and what it returns."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict

from ..security.levels import Assessment, Level

if TYPE_CHECKING:
    from ..runtime import Jarvis
    from ..security.permissions import Requester


class Params(BaseModel):
    """Base for tool arguments. Unknown arguments are an error, so typos never pass silently."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class NoParams(Params):
    pass


class ToolError(Exception):
    """An expected failure with a message that tells the owner and the model what to do."""


@dataclass(slots=True)
class Image:
    data: bytes
    mime: str = "image/png"
    label: str = ""


@dataclass(slots=True)
class ToolResult:
    summary: str  # one line for the owner
    content: str = ""  # what the model reads; defaults to the summary
    data: dict[str, Any] = field(default_factory=dict)  # structured, for the UI
    ok: bool = True
    untrusted: str = ""  # source label when the content did not come from the owner
    private: str = ""  # label when the content is the owner's private data
    images: list[Image] = field(default_factory=list)


@dataclass(slots=True)
class ToolContext:
    app: Jarvis
    who: Requester
    call_id: str
    output: Callable[[str], None] = lambda _text: None  # live output
    scratch: dict[str, Any] = field(default_factory=dict)  # shared between tools of one run


Handler = Callable[[Any, ToolContext], Awaitable[ToolResult]]
Assessor = Callable[[Any, ToolContext], "Assessment | Awaitable[Assessment]"]
Available = Callable[["Jarvis"], "tuple[bool, str]"]


@dataclass(slots=True, frozen=True)
class Tool:
    id: str
    name: str
    description: str
    params: type[Params]
    level: Level
    handler: Handler
    category: str
    method: str  # how it runs: "in process", "child process", "Windows API", ...
    assess: Assessor | None = None
    timeout_s: float = 30
    available: Available | None = None
    audit: Literal["full", "summary"] = "full"  # "summary" keeps argument values out of the log
    returns: dict[str, Any] = field(default_factory=lambda: {"type": "string"})
    owner_only: bool = False  # controls in the UI that models never see
    serial: bool = False  # never run side by side with other calls, even though it only reads
    repeatable: bool = True  # False when the same arguments mean something else next time, so no approval in advance

    def input_schema(self) -> dict[str, Any]:
        return compact_schema(self.params.model_json_schema())

    def describe(self, app: Jarvis) -> dict[str, Any]:
        ok, why = self.available(app) if self.available else (True, "")
        return {
            "id": self.id, "name": self.name, "description": self.description, "category": self.category, "level": int(self.level),
            "timeout_s": self.timeout_s, "method": self.method, "available": ok, "unavailable_reason": why, "audit": self.audit,
            "input_schema": self.input_schema(), "output_schema": self.returns, "owner_only": self.owner_only,
            "policy": app.settings.current.permissions.overrides.get(self.id),
        }  # fmt: skip


def compact_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Inline references and drop noise. Small local models have little room for schemas."""
    defs = schema.get("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            target = walk(defs[node["$ref"].rsplit("/", 1)[-1]])
            return {**target, **{k: walk(v) for k, v in node.items() if k != "$ref"}}
        out = {}
        for key, value in node.items():
            if key in ("title", "$defs", "additionalProperties") and not isinstance(value, dict):
                continue
            if key == "$defs":
                continue
            if key == "default" and value in (None, "", [], {}):
                continue
            if key == "properties":
                out[key] = {name: walk(sub) for name, sub in value.items()}
            else:
                out[key] = walk(value)
        any_of = out.get("anyOf")
        if any_of:  # Optional[X] becomes X
            real = [n for n in any_of if n.get("type") != "null"]
            if len(real) == 1:
                out.pop("anyOf")
                out = {**real[0], **out}
        return out

    result = walk(schema)
    result.setdefault("type", "object")
    result.setdefault("properties", {})
    return result


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def add(self, *tools: Tool) -> None:
        for tool in tools:
            if tool.id in self._tools:
                raise ValueError(f"duplicate tool id {tool.id}")
            if not inspect.iscoroutinefunction(tool.handler):
                raise TypeError(f"{tool.id}: the handler must be async")
            self._tools[tool.id] = tool

    def get(self, tool_id: str) -> Tool | None:
        return self._tools.get(tool_id)

    def all(self) -> list[Tool]:
        return sorted(self._tools.values(), key=lambda t: (t.category, t.id))
