"""Desktop control with the checks that keep it safe.

- Every action is tied to what is on screen now. A control is looked up again right before it is used,
  and a position from an old view is refused.
- Programs on the hands-off list, password fields and JARVIS's own control panel are never touched.
- The owner always wins: grabbing the mouse, the stop key or the top-left corner ends the action.
"""

from __future__ import annotations

import asyncio
import re
import sys
import threading
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, TypeVar

from ..security.levels import PolicyDenied
from .types import Backend, DesktopError, Element, Rect, Snapshot, WindowInfo

if TYPE_CHECKING:
    from ..runtime import Jarvis

T = TypeVar("T")
UI_TITLE = "JARVIS Control Center"  # also the title of the web page in ui/index.html
CLICKABLE = {"button", "link", "menu item", "tab", "checkbox", "radio button", "list item", "tree item", "combo box", "text field", "row", "slider", "spinner", "column header"}
TERMINALS = {
    "windowsterminal", "cmd", "powershell", "pwsh", "conhost", "openconsole", "mintty", "wt", "alacritty", "wezterm-gui", "putty", "kitty", "bash", "git-bash", "wsl", "ubuntu", "debian",
    "conemu", "conemu64", "hyper", "tabby", "mobaxterm", "termius", "securecrt", "warp", "powershell_ise",
}  # fmt: skip
# Not terminals, but Enter runs a line there just the same: the search of the Start menu, and quick launchers.
LAUNCHERS = {"searchhost", "searchapp", "searchui", "startmenuexperiencehost", "powertoys.powerlauncher", "microsoft.cmdpal.ui", "flow.launcher", "wox"}
# Keys that run nothing in a terminal. All others ask there first: Enter has more than one spelling, and a paste can bring its own.
QUIET_KEYS = {"up", "down", "left", "right", "home", "end", "pageup", "pagedown", "escape", "backspace", "delete", "tab", "ctrl+c"}
KEY_ALIASES = {
    "control": "ctrl", "windows": "win", "return": "enter", "esc": "escape", "del": "delete", "spacebar": "space", "pgup": "pageup", "pgdn": "pagedown", "ins": "insert",
    "page up": "pageup", "page down": "pagedown", "cmd": "win", "option": "alt", "plus": "+", "minus": "-",
}  # fmt: skip
MODIFIERS = ("ctrl", "alt", "shift", "win")


class _Stopped(Exception):
    pass


def fold(text: str) -> str:
    """Compare names the way people say them: no case, no accelerator marks, no trailing dots."""
    text = unicodedata.normalize("NFKC", text).casefold().replace("&", "")
    return re.sub(r"\s+", " ", re.sub(r"(?:…|\.\.\.)+$", "", text.strip())).strip()


def parse_keys(combo: str) -> list[str]:
    parts = [p.strip().lower() for p in re.split(r"\s*\+\s*(?=\S)", combo.strip()) if p.strip()]
    keys = [KEY_ALIASES.get(p, p) for p in parts]
    if not keys or len(keys) > 5 or any(len(k) > 12 for k in keys):
        raise DesktopError(f"'{combo}' is not a key combination.")
    return [k for k in keys if k in MODIFIERS] + [k for k in keys if k not in MODIFIERS]


def match_score(wanted: str, element: Element, role: str) -> int:
    name = fold(element.name)
    if not name:
        return 0
    if name == wanted:
        score = 100
    elif re.match(rf"{re.escape(wanted)}\s+(?:ctrl|alt|shift|f\d)", name) or name.rstrip(" :*") == wanted:
        score = 95
    elif re.match(rf"{re.escape(wanted)}\b", name):
        score = 75
    elif re.search(rf"\b{re.escape(wanted)}\b", name):
        score = 55
    elif len(wanted) > 3 and wanted in name:
        score = 40
    else:
        return 0
    score += 10 if element.role in CLICKABLE else -15 if element.role == "text" else 0
    score += 15 if role and element.role == role else 0
    return score - (0 if element.enabled else 25)


class Desktop:
    def __init__(self, app: Jarvis, backend: Backend | None = None) -> None:
        self._app = app
        self._backend = backend
        self._pool: ThreadPoolExecutor | None = None
        self._local = threading.local()  # each desktop thread knows only its own stop signal
        self._snapshots: OrderedDict[str, Snapshot] = OrderedDict()
        self._count = 0
        self._last_input = -100.0
        self._unsent: dict[int, str] = {}  # window -> what JARVIS typed into its command line without pressing Enter

    # -- plumbing -----------------------------------------------------------------------------
    def available(self) -> tuple[bool, str]:
        if not self._app.settings.current.desktop.enabled:
            return False, "Desktop control is turned off in Settings."
        if self._backend is None:
            if sys.platform != "win32":
                return False, "Desktop control works on Windows only."
            from .windows import WindowsBackend

            self._backend = WindowsBackend()
        return True, ""

    @property
    def _b(self) -> Backend:
        assert self._backend is not None
        return self._backend

    async def run(self, job: Callable[..., T], *args: Any, timeout: float = 15.0) -> T:
        """Run one job on the desktop thread. Cancelling the task stops the job at its next step."""
        ok, why = self.available()
        if not ok:
            raise DesktopError(why)
        if self._pool is None:
            self._pool = ThreadPoolExecutor(1, "desktop", initializer=self._b.start)
        stop = threading.Event()

        def work() -> T:
            self._local.stop = stop
            self._check()
            return job(*args)

        future = asyncio.get_running_loop().run_in_executor(self._pool, work)
        try:
            async with asyncio.timeout(timeout):
                return await asyncio.shield(future)
        except _Stopped:
            raise DesktopError("Stopped before it was finished.") from None
        except TimeoutError:
            stop.set()
            self._pool.shutdown(wait=False, cancel_futures=True)  # a hung program must not hang the next action
            self._pool = None
            raise DesktopError("The program did not answer in time.") from None
        except asyncio.CancelledError:
            stop.set()  # let the job release keys and buttons before anything else happens
            await asyncio.wait([future], timeout=2)
            if future.done() and not future.cancelled():
                future.exception()
            raise

    def _check(self) -> None:
        if self._app.estop.active:
            raise DesktopError("Emergency stop is active. Reset it to continue.")
        if (stop := getattr(self._local, "stop", None)) and stop.is_set():
            raise _Stopped

    def recent_input(self) -> str:
        """Approvals are refused while JARVIS itself is typing or clicking, so it can never press its own button."""
        return "JARVIS was using the mouse or keyboard at that moment. Press the button again." if time.monotonic() - self._last_input < 1.0 else ""

    def close(self) -> None:
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)

    # -- which window -------------------------------------------------------------------------
    @staticmethod
    def is_own(window: WindowInfo) -> bool:
        return UI_TITLE.casefold() in window.title.casefold()

    def _hands_off(self) -> set[str]:
        return {h.lower().removesuffix(".exe") for h in self._app.settings.current.desktop.hands_off}

    def check_window(self, window: WindowInfo, *, reading: bool = False) -> None:
        if self.is_own(window):
            raise PolicyDenied("JARVIS never operates its own control panel.")
        if window.app in self._hands_off():
            raise PolicyDenied(f"{window.process} is on your hands-off list, so JARVIS does not look at it or touch it.")
        if window.elevated and not reading:
            raise DesktopError(f"{window.process} runs as administrator, and Windows blocks input from JARVIS to it. Do this step yourself.")

    def _names(self, name: str) -> list[str]:
        from .apps import aliases

        return [fold(n) for n in aliases(name)]

    def windows(self) -> list[WindowInfo]:
        return [w for w in self._b.windows() if not self.is_own(w)]

    def target(self, name: str = "") -> WindowInfo:
        """The named window, or the front one. When the owner types in the control panel, that is the window behind it."""
        windows = self.windows()
        if name:
            names, ranked = self._names(name), []
            for order, window in enumerate(windows):
                title = fold(window.title)
                score = max((3 if n == window.app else 2 if re.search(rf"(?:^|[\s\-–|]){re.escape(n)}(?:$|[\s\-–|])", title) else 1 if n in title else 0) for n in names)
                if score:
                    ranked.append((-score, order, window))
            if not ranked:
                shown = ", ".join(w.title[:40] for w in windows[:6]) or "none"
                raise DesktopError(f"No open window matches '{name}'. Open windows: {shown}.")
            return min(ranked, key=lambda r: r[:2])[2]
        front = self._b.foreground()
        if front and not self.is_own(front) and front.title:
            return front
        visible = [w for w in windows if w.state != "minimized"]
        if visible:
            return visible[0]
        raise DesktopError("No window is open, or the screen is locked.")

    def bring_to_front(self, window: WindowInfo) -> None:
        if not self._b.exists(window.handle):
            raise DesktopError(f"The window '{window.title}' was closed.")
        self._last_input = time.monotonic()
        if not self._b.focus(window.handle):
            raise DesktopError(f"Windows did not let JARVIS bring '{window.title}' to the front. Click on it once and try again.")

    # -- looking ------------------------------------------------------------------------------
    def seen(self, window: WindowInfo) -> Rect:
        """The part of a window that is on the screen. Pictures show just that, so positions in them count from its corner."""
        return window.rect.clip(self._b.screen())

    def _thumb(self, window: WindowInfo) -> tuple[bytes, tuple[int, int]]:
        image = self._b.capture(window.rect).convert("L")
        image = image.resize((max(1, image.width // 8), max(1, image.height // 8)))
        return image.tobytes(), image.size

    def _store(self, window: WindowInfo, elements: list[Element], source: str, text: str = "") -> Snapshot:
        self._count += 1
        for index, element in enumerate(elements, 1):
            element.ref = f"e{index}"
        try:
            thumb, size = self._thumb(window)
        except DesktopError:
            thumb, size = b"", (0, 0)
        snapshot = Snapshot(f"s{self._count}", window, elements, source, text, thumb, size)  # type: ignore[arg-type]
        self._snapshots[snapshot.id] = snapshot
        while len(self._snapshots) > 6:
            self._snapshots.popitem(last=False)
        return snapshot

    def read(self, name: str = "", recognize: str = "auto") -> Snapshot:
        """Controls and text of a window. Falls back to text recognition for programs that expose nothing."""
        window = self.target(name)
        self.check_window(window, reading=True)
        if window.state == "minimized":
            raise DesktopError(f"'{window.title}' is minimized, so there is nothing to see. Restore it first.")
        elements = [] if recognize == "always" else self._b.elements(window.handle, 400)
        for handle in self._b.popups(window) if elements else []:
            elements += self._b.elements(handle, 80)
        text = "" if recognize == "always" else self._b.visible_text(window.handle, 8000)
        if recognize != "never" and (recognize == "always" or (len(elements) < 6 and len(text) < 40)):
            lines = self._b.ocr(self._picture(window.rect))
            left, top = self.seen(window).left, self.seen(window).top
            found = []
            for line in lines:
                box = line.box()
                found.append(Element(line.text, "text", Rect(box.left + left, box.top + top, box.right + left, box.bottom + top)))
            return self._store(window, [*elements, *found], "text recognition", "\n".join(line.text for line in lines))
        return self._store(window, elements, "controls", text)

    def snapshot(self, snapshot_id: str = "") -> Snapshot:
        snap = self._snapshots.get(snapshot_id) if snapshot_id else next(reversed(self._snapshots.values()), None)
        if snap is None:
            raise DesktopError("There is no current view of the screen. Use screen_read first.")
        age = time.monotonic() - snap.at
        if age > self._app.settings.current.desktop.snapshot_max_age_s:
            raise DesktopError(f"That view of the screen is {age:.0f} s old. Use screen_read again, then act on the new view.")
        return snap

    def _unchanged(self, snap: Snapshot, x: int, y: int) -> bool:
        """Is the picture around a point still what it was in the snapshot?"""
        current = next((w for w in self._b.windows() if w.handle == snap.window.handle), None)
        if current is None or current.rect != snap.window.rect or not snap.thumb:
            return False
        now, size = self._thumb(current)
        if size != snap.thumb_size:
            return False
        width, height = size
        cx, cy = (x - self.seen(current).left) // 8, (y - self.seen(current).top) // 8
        total = count = 0
        for row in range(max(0, cy - 3), min(height, cy + 4)):
            for col in range(max(0, cx - 8), min(width, cx + 9)):
                total += abs(now[row * width + col] - snap.thumb[row * width + col])
                count += 1
        return count > 0 and total / count < 14

    # -- finding ------------------------------------------------------------------------------
    def find(self, name: str, window: WindowInfo, role: str = "") -> Element:
        """The one control with this name. Unclear matches are an error, never a guess."""
        wanted = fold(name)
        if not wanted:
            raise DesktopError("Say what to click.")
        shell = self._b.shell()
        for handles in ([window.handle], self._b.popups(window), shell):
            pool = [e for h in handles for e in self._b.elements(h, 600)]
            for element in pool if handles is shell else ():
                element.shell = True
            scored = [(s, e) for e in pool if (s := match_score(wanted, e, role)) > 0]
            if not scored:
                continue
            best = max(s for s, _ in scored)
            top = [e for s, e in scored if s == best]
            unique = {(e.rect.center, e.role): e for e in top}
            if len(unique) == 1:
                return top[0]
            nested = [e for e in top if all(e.rect.left >= o.rect.left and e.rect.right <= o.rect.right and e.rect.top >= o.rect.top and e.rect.bottom <= o.rect.bottom for o in top)]
            if nested:  # the same control reported twice, one inside the other
                return nested[0]
            snap = self._store(window, top[:12], "controls")
            listing = "; ".join(f"[{e.ref}] {e.role} \"{e.name}\" at {e.rect.center[0]},{e.rect.center[1]}" for e in snap.elements)
            raise DesktopError(f"{len(unique)} controls match '{name}' in {window.title}: {listing}. Say which one.")
        return self._find_by_text(name, wanted, window)

    def _find_by_text(self, name: str, wanted: str, window: WindowInfo) -> Element:
        size, corner = len(wanted.split(" ")), self.seen(window)
        hits: list[Element] = []
        for line in self._b.ocr(self._picture(window.rect)):
            for start in range(0, len(line.words) - size + 1):
                if fold(" ".join(w for w, _ in line.words[start : start + size])) == wanted:
                    box = line.box(start, start + size)
                    hits.append(Element(name, "text", Rect(box.left + corner.left, box.top + corner.top, box.right + corner.left, box.bottom + corner.top)))
        if len(hits) == 1:
            return hits[0]
        if not hits:
            raise DesktopError(f"There is nothing called '{name}' in {window.title}. Use screen_read to see what is there.")
        snap = self._store(window, hits[:12], "text recognition")
        listing = "; ".join(f"[{e.ref}] at {e.rect.center[0]},{e.rect.center[1]}" for e in snap.elements)
        raise DesktopError(f"The text '{name}' appears {len(hits)} times: {listing}. Say which one.")

    def resolve(self, *, name: str = "", ref: str = "", role: str = "", window: str = "", snapshot: str = "") -> tuple[WindowInfo, Element]:
        """The control an action is about, as it is right now."""
        if ref:
            snap = self.snapshot(snapshot)
            element = next((e for e in snap.elements if e.ref == ref.strip("[] ")), None)
            if element is None:
                raise DesktopError(f"There is no [{ref}] in the current view.")
            target = snap.window
            if element.native is None and not self._unchanged(snap, *element.rect.center):
                raise DesktopError("The screen changed since that view. Use screen_read again.")
        else:
            target = self.target(window)
            self.check_window(target)
            element = self.find(name, target, role)
        self.check_window(target)
        fresh = self._b.refresh(element)
        if fresh is None or (ref and element.name and fold(fresh.name) != fold(element.name)):
            raise DesktopError(f"{element.label()} is no longer there. Use screen_read again.")
        if not fresh.enabled:
            raise DesktopError(f"{fresh.label()} is greyed out right now.")
        fresh.shell = element.shell
        return target, fresh

    # -- mouse --------------------------------------------------------------------------------
    def _glide(self, x: int, y: int) -> None:
        """Visible, interruptible movement. If the owner moves the mouse meanwhile, stop at once."""
        area, config = self._b.screen(), self._app.settings.current.desktop
        if not area.contains(x, y):
            raise DesktopError(f"{x},{y} is outside the screen.")
        x0, y0 = self._b.cursor()
        steps = max(1, round(config.move_duration_s * 80)) if (x0, y0) != (x, y) else 1
        for step in range(1, steps + 1):
            self._check()
            t = step / steps
            ease = t * t * (3 - 2 * t)
            px, py = round(x0 + (x - x0) * ease), round(y0 + (y - y0) * ease)
            self._last_input = time.monotonic()
            self._b.move(px, py)
            if step < steps:
                time.sleep(config.move_duration_s / steps)
            cx, cy = self._b.cursor()
            if config.corner_failsafe and cx <= area.left + 2 and cy <= area.top + 2 and (x > area.left + 40 or y > area.top + 40):
                self._app.estop.trigger("the mouse was moved to the top-left corner")
                self._check()
            if abs(cx - px) > 30 or abs(cy - py) > 30:
                raise DesktopError("You moved the mouse, so JARVIS stopped.")

    def _front_check(self, x: int, y: int, window: WindowInfo) -> None:
        """Whatever is under the pointer must be the program the action is meant for."""
        under = self._b.window_at(x, y)
        if under is None or under.pid == window.pid or under.handle == window.handle:
            return
        if under.handle in self._b.shell() or under.handle in {h for h in self._b.popups(window)}:
            return
        self.check_window(under)
        raise DesktopError(f"'{under.title or under.process}' is in front of that spot, so nothing was clicked.")

    def click(self, window: WindowInfo, x: int, y: int, kind: str = "single", *, element: Element | None = None) -> None:
        self.check_window(window)
        shell = self._b.shell()
        front = self._b.foreground()
        if window.handle not in shell and (front is None or front.pid != window.pid or self.is_own(front)):
            self.bring_to_front(window)
            if element is not None:
                moved = self._b.refresh(element)
                if moved is None:
                    raise DesktopError(f"{element.label()} disappeared when the window came to the front.")
                x, y = moved.rect.clip(self._b.screen()).center
        self._front_check(x, y, window)
        self._glide(x, y)
        self._front_check(x, y, window)  # something may have appeared while the pointer moved
        button = {"right": "right", "middle": "middle"}.get(kind, "left")
        for _ in range({"double": 2, "triple": 3}.get(kind, 1)):
            self._press(button, 0.03)
            time.sleep(0.05)

    def _press(self, button: str, hold: float) -> None:
        self._check()
        self._last_input = time.monotonic()
        self._b.button(button, True)
        try:
            time.sleep(hold)
        finally:
            self._b.button(button, False)
            self._last_input = time.monotonic()

    def drag(self, window: WindowInfo, start: tuple[int, int], end: tuple[int, int], into: int = 0) -> None:
        """`into` is the process the thing may be dropped into besides the window's own."""
        self.check_window(window)
        self.bring_to_front(window)
        self._front_check(*start, window)
        if (there := self._b.window_at(*end)) and there.pid != into:
            self._front_check(*end, window)
        self._glide(*start)
        self._check()
        self._b.button("left", True)
        try:
            time.sleep(0.12)
            self._glide(*end)
            time.sleep(0.12)
        finally:  # never leave the button held down, whatever happened
            self._b.button("left", False)
            self._last_input = time.monotonic()

    def scroll(self, window: WindowInfo, direction: str, amount: int) -> None:
        self.check_window(window)
        self.bring_to_front(window)
        x, y = self._b.cursor()
        if not window.rect.contains(x, y):
            self._glide(*window.rect.clip(self._b.screen()).center)
        for _ in range(amount):
            self._check()
            self._last_input = time.monotonic()
            self._b.wheel(1 if direction in ("up", "right") else -1, direction in ("left", "right"))
            time.sleep(0.02)

    # -- keyboard -----------------------------------------------------------------------------
    def is_terminal(self, window: WindowInfo, field: Element | None = None) -> bool:
        """What is typed here can run, so it follows the rules for commands. That includes the Run box and the address
        bar of the Explorer; of the fields in the Explorer only its search box takes no commands."""
        if window.console or window.app in TERMINALS or window.app in LAUNCHERS:
            return True
        field = field or self._b.focused()
        name = field.name if field else ""
        if window.app == "explorer":
            return not re.search(r"search|खोज", name, re.I)
        return bool(re.search(r"\bterminal\b", name, re.I))

    def unsent(self, window: WindowInfo) -> str:
        """What JARVIS typed there since the last Enter. It runs together with whatever comes next."""
        return self._unsent.get(window.handle, "")

    def _expect_no_terminal(self, window: WindowInfo) -> None:
        """Where the cursor is shows only once the window is in front, so the first look can be wrong."""
        if self.is_terminal(window):
            raise DesktopError(f"The cursor in {window.title} is where commands run. Nothing was typed. Try once more, and JARVIS asks first.")

    def type_text(self, window: WindowInfo, text: str, *, replace: bool = False, submit: bool = False, terminal: bool | None = None) -> str:
        """Types into whatever has the focus in the window. Returns the field's text afterwards when it can be read.
        `terminal` is what the owner was told about the place: does a command line get this?"""
        self.check_window(window)
        self.bring_to_front(window)
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if terminal is False and (submit or "\n" in text):
            self._expect_no_terminal(window)
        field = self._b.focused()
        if field and field.password:
            raise PolicyDenied("This is a password field. Type it yourself; JARVIS never handles passwords.")
        if replace:
            self._combo(["ctrl", "a"])
        if self.is_terminal(window):
            self._unsent[window.handle] = "" if submit else (self.unsent(window) + text).rpartition("\n")[2][-5000:]
        for piece in re.findall(r"\n|\t|[^\n\t]{1,8}", text):
            self._check()
            front = self._b.foreground()
            if front is None or front.pid != window.pid:
                raise DesktopError(f"Another window came to the front while typing, so JARVIS stopped. It may have typed part of the text into {window.title}.")
            self._last_input = time.monotonic()
            if piece in "\n\t":
                self._combo(["enter" if piece == "\n" else "tab"])
            else:
                self._b.char(piece)
            time.sleep(0.012)
        if submit:
            self._combo(["enter"])
        time.sleep(0.05)
        after = self._b.focused()
        return after.value if after and not after.password else ""

    def _combo(self, keys: list[str]) -> None:
        self._check()
        self._last_input = time.monotonic()
        held: list[str] = []
        try:
            for key in keys:
                self._b.key(key, True)
                held.append(key)
            time.sleep(0.02)
        finally:
            for key in reversed(held):
                self._b.key(key, False)
            self._last_input = time.monotonic()

    def press(self, window: WindowInfo | None, keys: list[str], times: int = 1, *, terminal: bool | None = None) -> None:
        if window is not None:
            self.check_window(window)
            self.bring_to_front(window)
            if terminal is False and "enter" in keys:
                self._expect_no_terminal(window)
            if {"enter", "escape"} & set(keys) or keys == ["ctrl", "c"]:
                self._unsent.pop(window.handle, None)
        for _ in range(times):
            if window is not None and ((front := self._b.foreground()) is None or front.pid != window.pid):
                raise DesktopError(f"Another window came to the front, so JARVIS pressed nothing more in {window.title}.")
            self._combo(keys)
            time.sleep(0.03)

    # -- other --------------------------------------------------------------------------------
    def capture(self, name: str = "", whole_screen: bool = False) -> tuple[Any, str]:
        """(picture, what it shows). Windows on the hands-off list are blacked out."""
        if whole_screen:
            return self._picture(None), "the whole screen"
        window = self.target(name)
        self.check_window(window, reading=True)
        if name and window.state == "minimized":
            raise DesktopError(f"'{window.title}' is minimized.")
        if name:
            self.bring_to_front(window)
            time.sleep(0.15)
        return self._picture(window.rect), window.title

    def _picture(self, rect: Rect | None) -> Any:
        """Part of the screen as the owner sees it, with every visible piece of a hands-off program painted black."""
        blocked, screen = self._hands_off(), self._b.screen()
        image, origin = self._b.capture(rect), rect.clip(screen) if rect else screen
        windows = [w for w in self._b.windows() if w.state != "minimized"]
        if any(w.app in blocked for w in windows):
            from PIL import Image, ImageDraw

            cover = Image.new("1", image.size)
            draw = ImageDraw.Draw(cover)
            for w in reversed(windows):  # from back to front, so that what lies in front counts
                area = w.rect.clip(origin)
                if area.width > 0 and area.height > 0 and (w.app in blocked or w.solid):
                    draw.rectangle((area.left - origin.left, area.top - origin.top, area.right - origin.left - 1, area.bottom - origin.top - 1), fill=int(w.app in blocked))
            image.paste((0, 0, 0), (0, 0), cover)
        return image

    def state(self) -> dict[str, Any]:
        front = self._b.foreground()
        return {"active": front.as_dict() if front else None, "windows": [w.as_dict() for w in self._b.windows()], "screen": self._b.screen().as_list(), "cursor": list(self._b.cursor())}
