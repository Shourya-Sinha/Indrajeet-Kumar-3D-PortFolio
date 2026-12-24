"""A simulated screen with windows and controls. It implements the same interface as the Windows backend,
so the checks in the desktop service can be tested on any computer."""

from __future__ import annotations

from dataclasses import replace

from PIL import Image, ImageDraw

from jarvis.desktop.types import Element, Line, Rect, WindowInfo

SCREEN = Rect(0, 0, 1000, 800)


class FakeDesktop:
    def __init__(self) -> None:
        self.stack: list[WindowInfo] = []  # front to back
        self.controls: dict[int, list[Element]] = {}
        self.texts: dict[int, str] = {}
        self.painted: dict[int, list[Line]] = {}  # text that only recognition can find
        self.pos = (500, 400)
        self.log: list[tuple] = []
        self.held: set[str] = set()
        self.clip = ""
        self.focus_on: Element | None = None
        self.on_move = lambda x, y: None  # lets a test act as the owner or as another program
        self.on_click = lambda element: None
        self.on_close = lambda window: True
        self.on_char = lambda text: None
        self.refuse_focus = False
        self.marks: dict[int, int] = {}

    # building a scene
    def window(self, title: str, process: str, rect: Rect = Rect(100, 100, 900, 700), **kw) -> WindowInfo:
        info = WindowInfo(1000 + len(self.controls), title, process, 50 + len(self.controls), rect, **kw)
        self.stack.insert(0, info)
        self.controls[info.handle] = []
        return info

    def add(self, window: WindowInfo, role: str, name: str, x: int, y: int, w: int = 80, h: int = 24, **kw) -> Element:
        element = Element(name, role, Rect(x, y, x + w, y + h), **kw)
        element.native = element
        self.controls[window.handle].append(element)
        return element

    def _by(self, handle: int) -> WindowInfo:
        return next(w for w in self.stack if w.handle == handle)

    # Backend interface
    def start(self) -> None: ...
    def windows(self): return [replace(w) for w in self.stack]
    def foreground(self): return replace(next(w for w in self.stack if w.state != "minimized")) if any(w.state != "minimized" for w in self.stack) else None
    def window_at(self, x, y): return next((replace(w) for w in self.stack if w.state != "minimized" and w.rect.contains(x, y)), None)
    def exists(self, handle): return any(w.handle == handle for w in self.stack)
    def popups(self, window): return [w.handle for w in self.stack if w.pid == window.pid and w.handle != window.handle]
    def shell(self): return []

    def focus(self, handle):
        if self.refuse_focus:
            return False
        window = self._by(handle)
        self.stack.remove(window)
        self.stack.insert(0, window)
        window.state = "normal" if window.state == "minimized" else window.state
        return True

    def show(self, handle, action):
        self._by(handle).state = {"minimize": "minimized", "maximize": "maximized", "restore": "normal"}[action]

    def close(self, handle):
        if self.on_close(self._by(handle)):
            self.stack.remove(self._by(handle))

    def elements(self, handle, limit): return [replace(e) for e in self.controls[handle]][:limit]

    def refresh(self, element):
        if element.native is None:
            return element
        live = any(element.native is e for pool in self.controls.values() for e in pool)
        return replace(element.native, ref=element.ref, native=element.native) if live else None

    def focused(self): return replace(self.focus_on) if self.focus_on else None
    def visible_text(self, handle, limit): return self.texts.get(handle, "")[:limit]
    def select_text(self, handle, text): return text in self.texts.get(handle, "")

    def capture(self, rect):
        area = (rect or SCREEN).clip(SCREEN)
        image = Image.new("RGB", (SCREEN.width, SCREEN.height), (20, 30, 40))
        draw = ImageDraw.Draw(image)
        for window in reversed([w for w in self.stack if w.state != "minimized"]):
            draw.rectangle((window.rect.left, window.rect.top, window.rect.right - 1, window.rect.bottom - 1), fill=(240, 240, 240))
            for i, e in enumerate(self.controls[window.handle]):
                draw.rectangle((e.rect.left, e.rect.top, e.rect.right, e.rect.bottom), fill=(60 + i * 20 % 150, 90, 150))
            if mark := self.marks.get(window.handle):
                draw.rectangle((window.rect.left, window.rect.top, window.rect.right, window.rect.top + 200), fill=(mark, 0, 0))
        return image.crop((area.left, area.top, area.right, area.bottom))

    def ocr(self, image): return self.painted.get(self.stack[0].handle, [])
    def cursor(self): return self.pos

    def move(self, x, y):
        self.pos = (x, y)
        self.on_move(x, y)

    def button(self, name, down):
        self.log.append(("down" if down else "up", name, *self.pos))
        (self.held.add if down else self.held.discard)(name)
        if not down:
            window = self.window_at(*self.pos)
            hit = next((e for e in self.controls[window.handle] if e.rect.contains(*self.pos)), None) if window else None
            if hit:
                self.focus_on = hit
                if hit.checked is not None:
                    hit.checked = not hit.checked
                self.on_click(hit)

    def wheel(self, notches, horizontal):
        self.log.append(("wheel", notches))
        self.marks[self.stack[0].handle] = (self.marks.get(self.stack[0].handle, 0) + 40) % 250

    def key(self, name, down):
        self.log.append(("key" if down else "keyup", name))
        (self.held.add if down else self.held.discard)(name)

    def char(self, text):
        self.log.append(("char", text))
        if self.focus_on:
            self.focus_on.value += text
        self.on_char(text)

    def clipboard(self): return self.clip
    def set_clipboard(self, text): self.clip = text
    def screen(self): return SCREEN

    @property
    def typed(self) -> str: return "".join(e[1] for e in self.log if e[0] == "char")
    @property
    def clicks(self) -> int: return sum(e[0] == "down" for e in self.log)
