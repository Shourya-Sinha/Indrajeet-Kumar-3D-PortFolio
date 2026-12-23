"""Windows calls behind desktop control: windows, input, UI Automation, capture and text recognition.

Input uses SendInput, which types any script including Hindi. Controls are found through UI Automation
with cached queries, so a whole window is read in one call. Everything here runs on one thread.
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from typing import Any

import psutil

from ..security.levels import PolicyDenied
from .types import DesktopError, Element, Line, Rect, WindowInfo

sys.coinit_flags = 0  # type: ignore[attr-defined]  # comtypes reads this on import: multithreaded COM

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
HWND, DWORD, BOOL = wintypes.HWND, wintypes.DWORD, wintypes.BOOL
_ENUM = ctypes.WINFUNCTYPE(BOOL, HWND, wintypes.LPARAM)


def _declare(lib: Any, name: str, result: Any, *args: Any) -> None:
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, list(args)


for _name, _result, *_args in (
    ("GetForegroundWindow", HWND),
    ("WindowFromPoint", HWND, wintypes.POINT),
    ("GetAncestor", HWND, HWND, wintypes.UINT),
    ("GetWindowTextW", ctypes.c_int, HWND, wintypes.LPWSTR, ctypes.c_int),
    ("GetClassNameW", ctypes.c_int, HWND, wintypes.LPWSTR, ctypes.c_int),
    ("GetWindowThreadProcessId", DWORD, HWND, ctypes.POINTER(DWORD)),
    ("IsWindow", BOOL, HWND), ("IsWindowVisible", BOOL, HWND), ("IsIconic", BOOL, HWND), ("IsZoomed", BOOL, HWND),
    ("GetWindowRect", BOOL, HWND, ctypes.POINTER(wintypes.RECT)),
    ("GetWindowLongPtrW", ctypes.c_ssize_t, HWND, ctypes.c_int),
    ("SetForegroundWindow", BOOL, HWND), ("BringWindowToTop", BOOL, HWND), ("ShowWindow", BOOL, HWND, ctypes.c_int),
    ("PostMessageW", BOOL, HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM),
    ("EnumWindows", BOOL, _ENUM, wintypes.LPARAM), ("EnumChildWindows", BOOL, HWND, _ENUM, wintypes.LPARAM),
    ("FindWindowW", HWND, wintypes.LPCWSTR, wintypes.LPCWSTR),
    ("GetCursorPos", BOOL, ctypes.POINTER(wintypes.POINT)),
    ("OpenClipboard", BOOL, HWND), ("CloseClipboard", BOOL), ("EmptyClipboard", BOOL),
    ("GetClipboardData", wintypes.HANDLE, wintypes.UINT), ("SetClipboardData", wintypes.HANDLE, wintypes.UINT, wintypes.HANDLE),
    ("IsClipboardFormatAvailable", BOOL, wintypes.UINT), ("RegisterClipboardFormatW", wintypes.UINT, wintypes.LPCWSTR),
    ("VkKeyScanW", ctypes.c_short, wintypes.WCHAR),
):  # fmt: skip
    _declare(user32, _name, _result, *_args)
_declare(kernel32, "GlobalAlloc", wintypes.HGLOBAL, wintypes.UINT, ctypes.c_size_t)
_declare(kernel32, "GlobalLock", wintypes.LPVOID, wintypes.HGLOBAL)
_declare(kernel32, "GlobalUnlock", BOOL, wintypes.HGLOBAL)
_declare(kernel32, "OpenProcess", wintypes.HANDLE, DWORD, BOOL, DWORD)
_declare(kernel32, "CloseHandle", BOOL, wintypes.HANDLE)
_declare(advapi32, "OpenProcessToken", BOOL, wintypes.HANDLE, DWORD, ctypes.POINTER(wintypes.HANDLE))
_declare(advapi32, "GetTokenInformation", BOOL, wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, DWORD, ctypes.POINTER(DWORD))
_declare(dwmapi, "DwmGetWindowAttribute", ctypes.c_long, HWND, DWORD, wintypes.LPVOID, DWORD)


class _Mouse(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", DWORD), ("flags", DWORD), ("time", DWORD), ("extra", ctypes.c_size_t)]


class _Key(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", DWORD), ("time", DWORD), ("extra", ctypes.c_size_t)]


class _Union(ctypes.Union):
    _fields_ = [("mouse", _Mouse), ("key", _Key)]


class _Input(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", DWORD), ("u", _Union)]


_declare(user32, "SendInput", wintypes.UINT, wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int)

VK = {
    "ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "enter": 0x0D, "tab": 0x09, "escape": 0x1B, "space": 0x20, "backspace": 0x08, "delete": 0x2E,
    "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "capslock": 0x14,
    "printscreen": 0x2C, "menu": 0x5D, "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF, "nexttrack": 0xB0, "prevtrack": 0xB1, "playpause": 0xB3,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
}  # fmt: skip
_EXTENDED = {"win", "delete", "insert", "home", "end", "pageup", "pagedown", "left", "up", "right", "down", "printscreen", "menu"}
_BUTTONS = {("left", True): 0x02, ("left", False): 0x04, ("right", True): 0x08, ("right", False): 0x10, ("middle", True): 0x20, ("middle", False): 0x40}

ROLES = {
    50000: "button", 50002: "checkbox", 50003: "combo box", 50004: "text field", 50005: "link", 50006: "image", 50007: "list item", 50008: "list", 50009: "menu",
    50010: "menu bar", 50011: "menu item", 50012: "progress bar", 50013: "radio button", 50015: "slider", 50016: "spinner", 50017: "status bar", 50018: "tabs",
    50019: "tab", 50020: "text", 50021: "toolbar", 50023: "tree", 50024: "tree item", 50025: "custom", 50026: "group", 50028: "grid", 50029: "row",
    50030: "document", 50031: "button", 50032: "window", 50033: "pane", 50035: "column header", 50036: "table",
}  # fmt: skip
_NEEDS_NAME = {"image", "list", "menu bar", "progress bar", "status bar", "tabs", "text", "toolbar", "tree", "custom", "group", "grid", "row", "window", "pane", "table", "menu"}

# UI Automation property and pattern numbers
P_RECT, P_TYPE, P_NAME, P_FOCUS, P_ENABLED, P_PASSWORD, P_OFFSCREEN, P_VALUE, P_TOGGLE = 30001, 30003, 30005, 30008, 30010, 30019, 30022, 30045, 30086
PATTERN_TEXT, PATTERN_SCROLL_ITEM = 10014, 10017
_CONCEALED = "ExcludeClipboardContentFromMonitorProcessing"
_CONSOLES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow", "mintty", "PuTTY", "VirtualConsoleClass"}


def make_dpi_aware() -> None:
    """Real pixels on every monitor. Must run before the process creates a window."""
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()


def _send(*events: _Input) -> None:
    array = (_Input * len(events))(*events)
    if user32.SendInput(len(events), array, ctypes.sizeof(_Input)) != len(events):
        raise DesktopError("Windows blocked the input. The screen may be locked, or the program runs as administrator.")


def _elevated(pid: int) -> bool:
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return True
    token = wintypes.HANDLE()
    try:
        if not advapi32.OpenProcessToken(handle, 0x0008, ctypes.byref(token)):
            return True
        value, size = DWORD(), DWORD()
        ok = advapi32.GetTokenInformation(token, 20, ctypes.byref(value), ctypes.sizeof(value), ctypes.byref(size))
        return bool(ok and value.value)
    finally:
        if token:
            kernel32.CloseHandle(token)
        kernel32.CloseHandle(handle)


class WindowsBackend:
    def __init__(self) -> None:
        self._names: dict[int, str] = {}
        self._admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        self._uia: Any = None
        self._lib: Any = None

    def start(self) -> None:
        """Runs once on the desktop thread."""
        import comtypes
        import comtypes.client

        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass  # this thread already has COM
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as lib

        self._lib = lib
        self._uia = comtypes.client.CreateObject(lib.CUIAutomation8, interface=lib.IUIAutomation2)
        self._uia.ConnectionTimeout, self._uia.TransactionTimeout = 2000, 6000

    # -- windows ------------------------------------------------------------------------------
    @staticmethod
    def _text(handle: int, call: Any = user32.GetWindowTextW) -> str:
        buffer = ctypes.create_unicode_buffer(512)
        call(handle, buffer, 512)
        return buffer.value

    def _pid(self, handle: int) -> int:
        pid = DWORD()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        return pid.value

    def _process(self, pid: int) -> str:
        if pid not in self._names:
            if len(self._names) > 500:
                self._names.clear()
            try:
                self._names[pid] = psutil.Process(pid).name()
            except psutil.Error:
                return "unknown"
        return self._names[pid]

    def _info(self, handle: int) -> WindowInfo:
        pid = self._pid(handle)
        name = self._process(pid)
        if name.lower() == "applicationframehost.exe":  # store apps live in a shared frame window
            inner: list[int] = []

            def child(h: int, _l: int) -> bool:
                if (p := self._pid(h)) != pid:
                    inner.append(p)
                return not inner

            user32.EnumChildWindows(handle, _ENUM(child), 0)
            if inner:
                pid, name = inner[0], self._process(inner[0])
        rect = wintypes.RECT()
        if dwmapi.DwmGetWindowAttribute(handle, 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
            user32.GetWindowRect(handle, ctypes.byref(rect))
        state = "minimized" if user32.IsIconic(handle) else "maximized" if user32.IsZoomed(handle) else "normal"
        console = self._text(handle, user32.GetClassNameW) in _CONSOLES
        solid = not user32.GetWindowLongPtrW(handle, -20) & 0x80020  # layered or transparent
        return WindowInfo(int(handle), self._text(handle), name, pid, Rect(rect.left, rect.top, rect.right, rect.bottom), state, not self._admin and _elevated(pid), console, solid)  # type: ignore[arg-type]

    def _handles(self) -> list[int]:
        found: list[int] = []

        def each(handle: int, _l: int) -> bool:
            if user32.IsWindowVisible(handle):
                found.append(int(handle))
            return True

        user32.EnumWindows(_ENUM(each), 0)
        return found

    def windows(self) -> list[WindowInfo]:
        out = []
        for handle in self._handles():
            style = user32.GetWindowLongPtrW(handle, -20)
            cloaked = DWORD()
            dwmapi.DwmGetWindowAttribute(handle, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
            tool = style & 0x80 and not style & 0x40000
            if cloaked.value or tool or not self._text(handle) or self._text(handle, user32.GetClassNameW) in ("Progman", "WorkerW", "Shell_TrayWnd"):
                continue
            info = self._info(handle)
            if info.state == "minimized" or (info.rect.width > 1 and info.rect.height > 1):
                out.append(info)
        return out

    def foreground(self) -> WindowInfo | None:
        handle = user32.GetForegroundWindow()
        return self._info(handle) if handle else None

    def window_at(self, x: int, y: int) -> WindowInfo | None:
        handle = user32.WindowFromPoint(wintypes.POINT(x, y))
        root = user32.GetAncestor(handle, 2) if handle else None
        return self._info(root) if root else None

    def exists(self, handle: int) -> bool:
        return bool(user32.IsWindow(handle))

    def popups(self, window: WindowInfo) -> list[int]:
        """Menus, dialogs and drop-downs of the same program are windows of their own."""
        return [h for h in self._handles() if h != window.handle and self._pid(h) == window.pid]

    def shell(self) -> list[int]:
        return [int(h) for name in ("Shell_TrayWnd", "Progman") if (h := user32.FindWindowW(name, None))]

    def focus(self, handle: int) -> bool:
        if user32.IsIconic(handle):
            user32.ShowWindow(handle, 9)
            time.sleep(0.15)
        for attempt in range(4):
            if user32.GetForegroundWindow() == handle:
                return True
            if attempt:  # Windows only lets the program with the latest input change the front window
                self.key("alt", True)
                self.key("alt", False)
            user32.SetForegroundWindow(handle)
            user32.BringWindowToTop(handle)
            time.sleep(0.08)
        return user32.GetForegroundWindow() == handle

    def show(self, handle: int, action: str) -> None:
        user32.ShowWindow(handle, {"minimize": 6, "maximize": 3, "restore": 9}[action])
        time.sleep(0.2)

    def close(self, handle: int) -> None:
        user32.PostMessageW(handle, 0x0010, 0, 0)  # WM_CLOSE: the program may still ask to save

    # -- controls -----------------------------------------------------------------------------
    def _request(self) -> Any:
        request = self._uia.CreateCacheRequest()
        for prop in (P_RECT, P_TYPE, P_NAME, P_FOCUS, P_ENABLED, P_PASSWORD, P_OFFSCREEN, P_VALUE, P_TOGGLE):
            request.AddProperty(prop)
        return request

    def _element(self, native: Any, cached: bool = True) -> Element:
        get = native.GetCachedPropertyValue if cached else native.GetCurrentPropertyValue
        r = native.CachedBoundingRectangle if cached else native.CurrentBoundingRectangle
        role = ROLES.get(native.CachedControlType if cached else native.CurrentControlType, "control")
        password = bool(get(P_PASSWORD))
        value, toggle = get(P_VALUE), get(P_TOGGLE)
        checked = bool(toggle) if role == "checkbox" and toggle in (0, 1) else None
        return Element(
            (get(P_NAME) or "").strip()[:200], role, Rect(r.left, r.top, r.right, r.bottom), "" if password or not isinstance(value, str) else value[:2000],
            bool(get(P_ENABLED)), bool(get(P_FOCUS)), password, checked, native=native,
        )  # fmt: skip

    def elements(self, handle: int, limit: int) -> list[Element]:
        import comtypes

        condition = self._uia.CreateAndCondition(self._uia.ControlViewCondition, self._uia.CreatePropertyCondition(P_OFFSCREEN, False))
        chromium = self._text(handle, user32.GetClassNameW).startswith("Chrome_WidgetWin")
        out: list[Element] = []
        for attempt in range(3 if chromium else 1):
            try:
                found = self._uia.ElementFromHandle(handle).FindAllBuildCache(4, condition, self._request())
            except comtypes.COMError as exc:
                raise DesktopError("This window does not answer. It may be busy; try again in a moment.") from exc
            out = []
            for index in range(found.Length if found else 0):
                element = self._element(found.GetElement(index))
                if element.rect.width <= 0 or element.rect.height <= 0 or (not element.name and element.role in _NEEDS_NAME):
                    continue
                out.append(element)
                if len(out) >= limit:
                    break
            if len(out) > 12 or attempt == 2:
                break
            time.sleep(0.5)  # browsers build their accessibility tree only after the first question
        return out

    def refresh(self, element: Element) -> Element | None:
        import comtypes

        if element.native is None:
            return element
        try:
            fresh = self._element(element.native, cached=False)
            if element.native.CurrentIsOffscreen:
                pattern = element.native.GetCurrentPattern(PATTERN_SCROLL_ITEM)
                if not pattern:
                    return None
                pattern.QueryInterface(self._lib.IUIAutomationScrollItemPattern).ScrollIntoView()
                time.sleep(0.25)
                fresh = self._element(element.native, cached=False)
        except (comtypes.COMError, ValueError):
            return None
        if fresh.rect.width <= 0:
            return None
        fresh.ref = element.ref
        return fresh

    def focused(self) -> Element | None:
        import comtypes

        for attempt in range(3):
            try:
                return self._element(self._uia.GetFocusedElementBuildCache(self._request()))
            except (comtypes.COMError, ValueError):
                return None
            except OSError:  # Windows itself can stumble over a field that is just being replaced
                time.sleep(0.05 * (attempt + 1))
        return None

    def _text_sources(self, handle: int) -> list[Any]:
        import comtypes

        make = self._uia.CreatePropertyCondition
        kinds = self._uia.CreateOrCondition(make(P_TYPE, 50030), make(P_TYPE, 50004))
        try:
            found = self._uia.ElementFromHandle(handle).FindAll(4, self._uia.CreateAndCondition(kinds, make(P_OFFSCREEN, False)))
        except comtypes.COMError:
            return []
        out = []
        for index in range(min(found.Length if found else 0, 12)):
            native = found.GetElement(index)
            try:
                if not native.CurrentIsPassword and (pattern := native.GetCurrentPattern(PATTERN_TEXT)):
                    out.append(pattern.QueryInterface(self._lib.IUIAutomationTextPattern))
            except (comtypes.COMError, ValueError):
                continue
        return out

    def visible_text(self, handle: int, limit: int) -> str:
        import comtypes

        parts: list[str] = []
        for pattern in self._text_sources(handle):
            try:
                ranges = pattern.GetVisibleRanges()
                for index in range(ranges.Length):
                    text = ranges.GetElement(index).GetText(limit).replace("\r\n", "\n").replace("\r", "\n").replace("\ufffc", " ").strip()
                    if text and text not in parts:
                        parts.append(text)
            except (comtypes.COMError, ValueError):
                continue
            if sum(map(len, parts)) >= limit:
                break
        return "\n".join(parts)[:limit]

    def select_text(self, handle: int, text: str) -> bool:
        import comtypes

        for pattern in self._text_sources(handle):
            try:
                if found := pattern.DocumentRange.FindText(text, False, True):
                    found.ScrollIntoView(True)
                    found.Select()
                    return True
            except (comtypes.COMError, ValueError):
                continue
        return False

    # -- seeing -------------------------------------------------------------------------------
    def screen(self) -> Rect:
        left, top, width, height = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        return Rect(left, top, left + width, top + height)

    def capture(self, rect: Rect | None) -> Any:
        import mss
        from PIL import Image

        area = rect.clip(self.screen()) if rect else self.screen()
        if area.width <= 0 or area.height <= 0:
            raise DesktopError("That part of the screen is not visible.")
        with mss.mss() as grabber:
            shot = grabber.grab({"left": area.left, "top": area.top, "width": area.width, "height": area.height})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def ocr(self, image: Any) -> list[Line]:
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.media.ocr import OcrEngine

        engine = OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            raise DesktopError("Windows has no text recognition language installed. Add one in Windows Settings > Language.")
        longest = max(image.size)
        scale = 2.0 if longest * 2 <= OcrEngine.max_image_dimension else min(1.0, OcrEngine.max_image_dimension / longest)
        picture = image.convert("RGBA")
        if scale != 1.0:
            picture = picture.resize((round(image.width * scale), round(image.height * scale)))
        bitmap = SoftwareBitmap.create_copy_from_buffer(picture.tobytes(), BitmapPixelFormat.RGBA8, picture.width, picture.height)
        lines = []
        for line in engine.recognize_async(bitmap).get().lines:
            words = []
            for word in line.words:
                b = word.bounding_rect
                words.append((word.text, Rect(round(b.x / scale), round(b.y / scale), round((b.x + b.width) / scale), round((b.y + b.height) / scale))))
            if words:
                lines.append(Line(words))
        return lines

    # -- input --------------------------------------------------------------------------------
    def cursor(self) -> tuple[int, int]:
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        return point.x, point.y

    def move(self, x: int, y: int) -> None:
        area = self.screen()
        nx = round((x - area.left) * 65535 / max(area.width - 1, 1))
        ny = round((y - area.top) * 65535 / max(area.height - 1, 1))
        _send(_Input(0, _Union(mouse=_Mouse(nx, ny, 0, 0x0001 | 0x8000 | 0x4000, 0, 0))))

    def button(self, name: str, down: bool) -> None:
        _send(_Input(0, _Union(mouse=_Mouse(0, 0, 0, _BUTTONS[(name, down)], 0, 0))))

    def wheel(self, notches: int, horizontal: bool) -> None:
        _send(_Input(0, _Union(mouse=_Mouse(0, 0, DWORD(notches * 120).value, 0x1000 if horizontal else 0x0800, 0, 0))))

    def key(self, name: str, down: bool) -> None:
        code = VK.get(name)
        if code is None:
            scan = user32.VkKeyScanW(name)
            if len(name) != 1 or scan == -1:
                raise DesktopError(f"There is no key called '{name}'.")
            code = scan & 0xFF
        flags = (0 if down else 0x0002) | (0x0001 if name in _EXTENDED else 0)
        _send(_Input(1, _Union(key=_Key(code, user32.MapVirtualKeyW(code, 0), flags, 0, 0))))

    def char(self, text: str) -> None:
        events = []
        units = text.encode("utf-16-le")
        for i in range(0, len(units), 2):
            unit = int.from_bytes(units[i : i + 2], "little")
            events += [_Input(1, _Union(key=_Key(0, unit, 0x0004, 0, 0))), _Input(1, _Union(key=_Key(0, unit, 0x0004 | 0x0002, 0, 0)))]
        if events:
            _send(*events)

    # -- clipboard ----------------------------------------------------------------------------
    @staticmethod
    def _open_clipboard() -> None:
        for _ in range(10):
            if user32.OpenClipboard(None):
                return
            time.sleep(0.03)
        raise DesktopError("Another program is using the clipboard. Try again.")

    def clipboard(self) -> str:
        if user32.IsClipboardFormatAvailable(user32.RegisterClipboardFormatW(_CONCEALED)):
            raise PolicyDenied("The clipboard holds something a password manager marked as private.")
        self._open_clipboard()
        try:
            handle = user32.GetClipboardData(13)
            pointer = kernel32.GlobalLock(handle) if handle else None
            if not pointer:
                return ""
            try:
                return ctypes.wstring_at(pointer)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

    def set_clipboard(self, text: str) -> None:
        data = ctypes.create_unicode_buffer(text)
        handle = kernel32.GlobalAlloc(0x0002, ctypes.sizeof(data))
        pointer = kernel32.GlobalLock(handle)
        ctypes.memmove(pointer, data, ctypes.sizeof(data))
        kernel32.GlobalUnlock(handle)
        self._open_clipboard()
        try:
            user32.EmptyClipboard()
            if not user32.SetClipboardData(13, handle):
                raise DesktopError("Windows did not accept the text for the clipboard.")
        finally:
            user32.CloseClipboard()
