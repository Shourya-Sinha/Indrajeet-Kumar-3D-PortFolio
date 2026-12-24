"""What the desktop layer talks about, independent of the operating system."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from ..tools.base import ToolError


class DesktopError(ToolError):
    """Something on the screen did not allow the action. The message says what and what to do."""


@dataclass(slots=True, frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def clip(self, other: Rect) -> Rect:
        return Rect(max(self.left, other.left), max(self.top, other.top), min(self.right, other.right), min(self.bottom, other.bottom))

    def as_list(self) -> list[int]:
        return [self.left, self.top, self.right, self.bottom]


@dataclass(slots=True)
class WindowInfo:
    handle: int
    title: str
    process: str  # "notepad.exe"
    pid: int
    rect: Rect
    state: Literal["normal", "minimized", "maximized"] = "normal"
    elevated: bool = False  # runs with more rights than JARVIS, so Windows blocks input to it
    console: bool = False  # a text window, where what is typed goes to a shell or another program
    solid: bool = True  # False when windows behind it may show through

    @property
    def app(self) -> str:
        return self.process.lower().removesuffix(".exe")

    def as_dict(self) -> dict[str, Any]:
        return {"handle": self.handle, "title": self.title, "process": self.process, "pid": self.pid, "rect": self.rect.as_list(), "state": self.state}


@dataclass(slots=True)
class Element:
    name: str
    role: str
    rect: Rect
    value: str = ""
    enabled: bool = True
    focused: bool = False
    password: bool = False
    checked: bool | None = None
    ref: str = ""
    native: Any = field(default=None, repr=False)  # the live object, or None for text found by OCR
    shell: bool = False  # on the taskbar or the desktop, not in a window

    def label(self) -> str:
        return f'"{self.name}"' if self.name else f"the {self.role}"


@dataclass(slots=True)
class Line:
    """One line found by text recognition, with the position of every word."""

    words: list[tuple[str, Rect]]

    @property
    def text(self) -> str:
        return " ".join(w for w, _ in self.words)

    def box(self, start: int = 0, end: int | None = None) -> Rect:
        boxes = [r for _, r in self.words[start:end]]
        return Rect(min(r.left for r in boxes), min(r.top for r in boxes), max(r.right for r in boxes), max(r.bottom for r in boxes))


@dataclass(slots=True)
class Snapshot:
    """What was on screen at one moment. Actions refer to it and are refused once it is out of date."""

    id: str
    window: WindowInfo
    elements: list[Element]
    source: Literal["controls", "text recognition"]
    text: str = ""
    thumb: bytes = b""  # small grayscale copy of the window, to notice changes
    thumb_size: tuple[int, int] = (0, 0)
    at: float = field(default_factory=time.monotonic)


class Backend(Protocol):
    """One implementation per operating system. All calls happen on one dedicated thread."""

    def start(self) -> None: ...
    def windows(self) -> list[WindowInfo]: ...  # front to back
    def foreground(self) -> WindowInfo | None: ...
    def window_at(self, x: int, y: int) -> WindowInfo | None: ...
    def focus(self, handle: int) -> bool: ...
    def show(self, handle: int, action: str) -> None: ...
    def close(self, handle: int) -> None: ...
    def exists(self, handle: int) -> bool: ...
    def elements(self, handle: int, limit: int) -> list[Element]: ...
    def popups(self, window: WindowInfo) -> list[int]: ...
    def shell(self) -> list[int]: ...  # taskbar and desktop
    def refresh(self, element: Element) -> Element | None: ...  # None when it is gone
    def focused(self) -> Element | None: ...
    def visible_text(self, handle: int, limit: int) -> str: ...
    def select_text(self, handle: int, text: str) -> bool: ...
    def capture(self, rect: Rect | None) -> Any: ...
    def ocr(self, image: Any) -> list[Line]: ...
    def cursor(self) -> tuple[int, int]: ...
    def move(self, x: int, y: int) -> None: ...
    def button(self, name: str, down: bool) -> None: ...
    def wheel(self, notches: int, horizontal: bool) -> None: ...
    def key(self, name: str, down: bool) -> None: ...
    def char(self, text: str) -> None: ...
    def clipboard(self) -> str: ...
    def set_clipboard(self, text: str) -> None: ...
    def screen(self) -> Rect: ...
