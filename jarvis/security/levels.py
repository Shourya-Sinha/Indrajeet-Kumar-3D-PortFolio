"""Permission levels and the facts a tool reports about one concrete call."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any


class Level(IntEnum):
    READ = 1
    NORMAL = 2
    ELEVATED = 3
    CRITICAL = 4


LEVEL_NAMES = {Level.READ: "Read only", Level.NORMAL: "Normal", Level.ELEVATED: "Elevated", Level.CRITICAL: "Critical"}

# What a call can do beyond reading. Used to raise the bar after untrusted content was read.
EGRESS = "egress"  # sends data to another host
INPUT = "input"  # types, clicks or launches things on the desktop
EXEC = "exec"  # runs a program
WRITE = "write"  # changes files or settings


@dataclass(slots=True)
class Assessment:
    """Computed by code from the validated arguments, never from what a model says about them."""

    level: Level
    summary: str
    target: str = ""
    grant_key: str = ""  # empty: an approval covers this one call only
    effects: frozenset[str] = frozenset()
    origin: str = ""
    detail: dict[str, Any] = field(default_factory=dict)
    deny: str = ""  # refused regardless of policy
    ask: str = ""  # reason to ask even when the level is allowed
    confirm_phrase: str = ""

    @property
    def key(self) -> str:
        """What a permission that lasts covers. A special reason to ask is part of it, so allowing ordinary clicks never covers "Delete"."""
        return f"{self.grant_key}|{self.ask}" if self.grant_key and self.ask else self.grant_key


class PolicyDenied(Exception):
    """A policy refused the operation. The message is safe to show to the owner and the model."""
