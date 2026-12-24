"""A browser window that JARVIS drives: Edge or Chrome with a profile of its own, through Playwright.

The owner's normal browser profile is never touched. Pages are read as a visitor sees them, controls get numbers, and
an action only happens if the control still is what it was when the page was read.
"""

from __future__ import annotations

import asyncio
import gc
import importlib.util
import logging
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from ..core.extras import how_to_add
from ..security.levels import PolicyDenied
from ..security.risky import SECRET_AUTOCOMPLETE, SECRET_FIELD
from ..security.urls import is_public_ip
from ..tools.base import ToolError

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext, Page, Route

    from ..runtime import Jarvis

log = logging.getLogger("jarvis.browser")

_CONTROLS = r"""
() => {
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  const name = e => {
    const ids = (e.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean);
    const by = clean(ids.map(i => (document.getElementById(i) || {}).innerText).join(' '));
    const label = e.labels && e.labels.length ? clean(e.labels[0].innerText) : '';
    const button = e.tagName === 'INPUT' && /^(submit|button|reset)$/i.test(e.type) ? e.value : '';
    return (clean(e.getAttribute('aria-label')) || by || label || clean(button) || clean(e.innerText) || clean(e.placeholder) || clean(e.title) || clean(e.alt) || clean((e.querySelector('img[alt]') || {}).alt) || clean(e.name) || '').slice(0, 120);
  };
  document.querySelectorAll('[data-jarvis]').forEach(e => e.removeAttribute('data-jarvis'));
  const out = [];
  const wanted = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=link],[role=checkbox],[role=radio],[role=tab],[role=menuitem],[role=option],[role=switch],[role=combobox],[role=textbox],[contenteditable=""],[contenteditable=true]';
  for (const e of document.querySelectorAll(wanted)) {
    const box = e.getBoundingClientRect(), style = getComputedStyle(e);
    if (box.width < 2 || box.height < 2 || style.visibility === 'hidden' || style.display === 'none' || Number(style.opacity) < 0.05) continue;
    const secret = e.type === 'password' || /password|one-time-code|^cc-/i.test(e.autocomplete || '');
    const n = out.length + 1;
    e.setAttribute('data-jarvis', n);
    out.push({
      n, opens: e.target === '_blank', tag: e.tagName.toLowerCase(), type: (e.type || '').toLowerCase(), role: e.getAttribute('role') || '', name: name(e), href: e.tagName === 'A' ? e.href : '',
      value: secret ? '' : clean(e.value === undefined ? '' : String(e.value)).slice(0, 80), secret, autocomplete: e.autocomplete || '',
      checked: e.checked === true || e.getAttribute('aria-checked') === 'true', disabled: e.disabled === true || e.getAttribute('aria-disabled') === 'true',
      visible: box.top < innerHeight && box.bottom > 0, options: e.tagName === 'SELECT' ? [...e.options].slice(0, 30).map(o => clean(o.text)) : [],
    });
    if (out.length >= 400) break;
  }
  return out;
}
"""
_TEXT = r"""
() => {
  const best = [...document.querySelectorAll('main, article, [role=main]')].map(e => e.innerText || '').sort((a, b) => b.length - a.length)[0] || '';
  const all = document.body ? document.body.innerText || '' : '';
  return best.length >= 400 && best.length > all.length * 0.25 ? best : all;
}
"""


class Browser:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self._playwright: Any = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._lock = asyncio.Lock()
        self._hosts: dict[str, tuple[float, bool]] = {}
        self.controls: list[dict[str, Any]] = []
        self.read_at = ""  # the address the controls belong to
        self.blocked: list[str] = []
        app.settings.on_change(self._on_settings)

    def _on_settings(self, _settings: Any, changed: set[str]) -> None:
        """An open window has the old settings, and one that is not allowed any more must not stay open."""
        loop = self._app.loop
        if "browser" in changed and self._context is not None and loop and loop.is_running():
            loop.call_soon_threadsafe(lambda: self._app.spawn(self.close(), "browser closed after a change of its settings"))

    # -- starting -----------------------------------------------------------------------------
    def channel(self) -> tuple[str, str]:
        """(channel, program). One of them is set when a browser was found."""
        s = self._app.settings.current.browser
        if s.executable:
            return ("", s.executable) if Path(s.executable).is_file() else ("", "")
        if sys.platform == "win32":
            roots = [os.environ.get(k, "") for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
            places = {"msedge": r"Microsoft\Edge\Application\msedge.exe", "chrome": r"Google\Chrome\Application\chrome.exe"}
            found = [c for c, path in places.items() if any(r and (Path(r) / path).is_file() for r in roots)]
        else:
            found = [c for c, names in (("chrome", ("google-chrome", "google-chrome-stable")), ("msedge", ("microsoft-edge", "microsoft-edge-stable"))) if any(shutil.which(n) for n in names)]
            # Chrome and Edge first: their packages bring what Ubuntu asks for before a browser may use its sandbox.
            if (s.channel == "chromium" or (s.channel == "auto" and not found)) and (exe := shutil.which("chromium") or shutil.which("chromium-browser")):
                return "", exe
        if s.channel in ("msedge", "chrome"):
            return (s.channel, "") if s.channel in found else ("", "")
        return (found[0], "") if found else ("", "")

    def available(self) -> tuple[bool, str]:
        if not self._app.settings.current.browser.enabled:
            return False, "Browser control is switched off in the settings."
        if importlib.util.find_spec("playwright") is None:
            return False, f"Not installed. {how_to_add('browser')}"
        if not any(self.channel()):
            return False, "Edge or Chrome was not found. Install one, or set its path in Settings > Browser."
        return True, ""

    async def _start(self) -> Page:
        if self._context is None:
            from playwright.async_api import async_playwright

            s = self._app.settings.current.browser
            channel, program = self.channel()
            screen = sys.platform in ("win32", "darwin") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
            headless = s.headless == "yes" or (s.headless == "auto" and not screen)
            options: dict[str, Any] = {"channel": channel} if channel else {"executable_path": program}
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                raise ToolError("JARVIS runs as root. Then the browser would have no sandbox around web pages, so it is not started. Run JARVIS as a normal user.")
            self._playwright = await async_playwright().start()
            try:
                self._context = await self._playwright.chromium.launch_persistent_context(
                    str(self._app.paths.browser_profile), headless=headless, accept_downloads=False, service_workers="block", viewport=None if not headless else {"width": 1280, "height": 900},
                    chromium_sandbox=True, **options,  # Playwright leaves the sandbox off unless told otherwise
                )  # fmt: skip
            except Exception as exc:
                await self._playwright.stop()
                self._playwright = None
                if re.search("no usable sandbox|sandboxing failed", str(exc), re.I):
                    raise ToolError("The browser did not start, because this system does not give it a sandbox around web pages. The packages of Google Chrome and Microsoft Edge bring what is needed.") from exc
                raise ToolError(f"The browser did not start: {str(exc).splitlines()[0][:300]}") from exc
            self._context.set_default_timeout(15_000)
            await self._context.route("**/*", self._gate)
            self._context.on("page", self._switch)
            self._context.on("close", self._gone)
            self._app.audit.log("system", "browser started", target=channel or program)
        page = self._page if self._page and not self._page.is_closed() else None
        if page is None:
            open_pages = [p for p in self._context.pages if not p.is_closed()]
            page = open_pages[-1] if open_pages else await self._context.new_page()
        self._page = page
        return page

    def _switch(self, page: Page) -> None:
        """A click can open a new tab; the work goes on there."""
        self._page = page
        self.controls = []

    def _gone(self, *_args: Any) -> None:
        self._context = self._page = None
        self.controls = []

    async def _gate(self, route: Route) -> None:
        """Every request of every page passes here, so no page can reach this computer or the home network."""
        url = route.request.url
        try:
            if url.startswith(("http://", "https://")) and not await self._allowed(url):
                self.blocked = [*self.blocked[-20:], url]
                await route.abort("blockedbyclient")
            elif url.startswith("file:"):
                await route.abort("blockedbyclient")
            else:
                await route.continue_()
        except Exception:  # the page was closed or went on in the meantime
            return

    async def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        host = parts.hostname or ""
        key = f"{host}:{parts.port or ''}"
        known = self._hosts.get(key)
        if known and time.monotonic() - known[0] < 60:
            return known[1]
        try:
            private = any(not is_public_ip(ip) for ip in await self._app.url_policy.resolve(url))
        except PolicyDenied:
            private = False  # unknown name: the browser shows its own error
        own = private and parts.port == self._app.settings.current.server.port
        verdict = not own and (not private or self._app.settings.current.browser.allow_private_hosts)
        self._hosts[key] = (time.monotonic(), verdict)
        return verdict

    async def close(self) -> None:
        context, playwright = self._context, self._playwright
        self._gone()
        self._playwright = None
        for part in (context.close if context else None, playwright.stop if playwright else None):
            if part:
                try:
                    async with asyncio.timeout(8):
                        await part()
                except Exception as exc:  # it is closing anyway
                    log.debug("browser did not close cleanly: %s", exc)
        # A driver that outlived its stop must be collected here, while the loop is
        # still alive. Collected after the loop is closed, its transport raises
        # "Event loop is closed" and CI shows a red annotation for a passing job.
        del context, playwright, part
        gc.collect()

    # -- using ----------------------------------------------------------------------------------
    async def open(self, url: str, new_tab: bool = False) -> dict[str, Any]:
        address = await self._app.url_policy.check(url, allow_private=self._app.settings.current.browser.allow_private_hosts)
        async with self._lock:
            page = await self._start()
            if new_tab and page.url not in ("", "about:blank"):
                assert self._context is not None
                page = self._page = await self._context.new_page()
            self.controls = []
            try:
                answer = await page.goto(address, wait_until="domcontentloaded", timeout=30_000)
            except Exception as exc:
                raise ToolError(f"{urlsplit(address).hostname} did not open: {_reason(exc)}") from exc
            await self._settle(page)
            return {"url": page.url, "title": await page.title(), "status": answer.status if answer else 0}

    @staticmethod
    async def _settle(page: Page) -> None:
        try:
            await page.wait_for_load_state("networkidle", timeout=2500)
        except Exception:  # pages that never stop loading are normal
            return

    async def read(self) -> dict[str, Any]:
        async with self._lock:
            page = await self._current()
            text = await page.evaluate(_TEXT)
            self.controls = await page.evaluate(_CONTROLS)
            for c in self.controls:
                c["secret"] = c["secret"] or bool(SECRET_AUTOCOMPLETE.search(c["autocomplete"])) or (c["tag"] in ("input", "textarea") and bool(SECRET_FIELD.search(c["name"])))
                if c["secret"]:
                    c["value"] = ""
            self.read_at = page.url
            return {"url": page.url, "title": await page.title(), "text": text, "controls": self.controls}

    async def _current(self) -> Page:
        if self._context is None or self._page is None or self._page.is_closed():
            raise ToolError("No page is open in JARVIS's browser. Use browser_open first.")
        return self._page

    def find(self, target: str) -> dict[str, Any]:
        """A control of the page as it was read last, by number or by name."""
        if not self.controls:
            raise ToolError("Read the page with browser_read first.")
        text = target.strip().strip("\"'")
        if text.isdigit():
            if control := next((c for c in self.controls if c["n"] == int(text)), None):
                return control
            raise ToolError(f"There is no control number {text}. Read the page again.")
        low = text.lower()
        for match in (lambda c: c["name"].lower() == low, lambda c: low in c["name"].lower()):
            hits = [c for c in self.controls if match(c) and not c["disabled"]]
            if len(hits) == 1:
                return hits[0]
            if hits:
                raise ToolError(f"{len(hits)} controls fit '{text}': " + ", ".join(f"{c['n']} {c['name']} ({c['role'] or c['tag']})" for c in hits[:8]) + ". Give the number.")
        raise ToolError(f"No control is called '{text}'. Read the page again, or give a number.")

    async def act(self, action: str, target: str = "", text: str = "") -> dict[str, Any]:
        async with self._lock:
            page = await self._current()
            before, tabs = page.url, len(page.context.pages)
            if action in ("back", "forward", "reload"):
                self.controls = []
                await getattr(page, {"back": "go_back", "forward": "go_forward", "reload": "reload"}[action])(wait_until="domcontentloaded")
            elif action == "scroll":
                await page.mouse.wheel(0, -700 if text.lower().startswith("u") else 700)
            else:
                if page.url != self.read_at:
                    raise ToolError("The page changed since it was read. Read it again first.")
                control = self.find(target)
                spot = page.locator(f'[data-jarvis="{control["n"]}"]')
                if await spot.count() != 1:
                    raise ToolError("The page changed since it was read. Read it again first.")
                if control["disabled"]:
                    raise ToolError(f"'{control['name']}' is switched off on the page.")
                try:
                    await self._do(page, spot, control, action, text)
                except ToolError:
                    raise
                except Exception as exc:
                    raise ToolError(f"That did not work on '{control['name'] or control['n']}': {_reason(exc)}") from exc
                if action in ("click", "press"):  # a new tab is announced a moment after the click
                    for _ in range(60 if control["opens"] else 5):
                        if len(page.context.pages) != tabs:
                            break
                        await asyncio.sleep(0.05)
            await self._settle(self._page or page)
            now = await self._current()
            if now.url != before:
                self.controls = []
            return {"url": now.url, "title": await now.title(), "moved": now.url != before}

    async def _do(self, page: Page, spot: Any, control: dict[str, Any], action: str, text: str) -> None:
        if action == "click":
            await spot.click(timeout=8000)
        elif action in ("fill", "type"):
            if control["secret"]:
                raise PolicyDenied(f"'{control['name'] or 'This field'}' takes a password, code or card number. Type it yourself in the window; JARVIS never does.")
            await spot.fill(text, timeout=8000)
        elif action == "select":
            await spot.select_option(label=text, timeout=8000)
        elif action == "press":
            await spot.press(text or "Enter", timeout=8000)
        else:
            raise ToolError(f"'{action}' is not known.")

    async def tabs(self) -> list[dict[str, Any]]:
        if self._context is None:
            return []
        return [{"n": i, "title": await p.title(), "url": p.url, "active": p is self._page} for i, p in enumerate(self._context.pages, 1) if not p.is_closed()]

    async def tab(self, action: str, number: int) -> None:
        async with self._lock:
            pages = [p for p in (self._context.pages if self._context else []) if not p.is_closed()]
            if not 1 <= number <= len(pages):
                raise ToolError(f"There is no tab {number}.")
            page = pages[number - 1]
            self.controls = []
            if action == "close":
                await page.close()
                self._page = next((p for p in reversed(pages) if p is not page and not p.is_closed()), None)
            else:
                self._page = page
                await page.bring_to_front()

    async def screenshot(self) -> bytes:
        async with self._lock:
            return await (await self._current()).screenshot(type="png", timeout=10_000)


def _reason(exc: Exception) -> str:
    text = str(exc)
    for sign, words in (("ERR_NAME_NOT_RESOLVED", "the name was not found"), ("ERR_BLOCKED_BY_CLIENT", "JARVIS blocked it, because it leads to this computer or the home network"), ("ERR_CONNECTION", "no connection"), ("ERR_CERT", "its certificate is not valid"), ("ERR_ABORTED", "it is a download or was cancelled"), ("Timeout", "it took too long")):
        if sign in text:
            return words
    return text.splitlines()[0][:200] if text else type(exc).__name__
