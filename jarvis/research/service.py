"""Finding and reading things on the web, and keeping what was learned together with its sources."""

from __future__ import annotations

import asyncio
import html
import json
import re
import tempfile
import time
from collections import OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlsplit

import httpx

from ..core.db import dumps, new_id
from ..core.net import AGENT, guarded_client, read_limited
from ..memory.store import fts_query
from ..security.levels import PolicyDenied
from ..security.untrusted import warning_signs
from ..tools.base import ToolError
from ..tools.extract import extract_text
from .page import Page, read_html

if TYPE_CHECKING:
    from ..runtime import Jarvis

MAX_PAGE = 12_000_000
KEEP = 600  # seconds a page stays in memory, so asking about it twice does not load it twice
ENGINES = {
    "tavily": ("Tavily", "Web search made for assistants. The free plan needs an account but no card.", "https://app.tavily.com"),
    "brave": ("Brave Search", "An independent web index. Needs an account with a card; a monthly credit covers light use.", "https://api-dashboard.search.brave.com"),
    "searxng": ("SearXNG", "Your own search server. JSON answers must be switched on in its settings.", "https://docs.searxng.org"),
    "wikipedia": ("Wikipedia", "Encyclopedia articles only. Works without an account.", "https://www.wikipedia.org"),
}

SEARCH_KEYS = ("search:tavily", "search:brave")  # their names in the credential store


class Research:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self._pages: OrderedDict[str, tuple[float, Page]] = OrderedDict()

    def client(self, **options: Any) -> httpx.AsyncClient:
        settings = self._app.settings.current
        allow = settings.browser.allow_private_hosts
        return guarded_client(settings.server.port, allow_private=lambda _h: allow, follow_redirects=True, max_redirects=6, timeout=20, **options)

    # -- searching ------------------------------------------------------------------------------
    def engines(self) -> list[dict[str, Any]]:
        out = []
        for engine, (name, about, home) in ENGINES.items():
            why = ""
            if engine in ("tavily", "brave") and not self._app.secrets.get(f"search:{engine}"):
                why = "Needs a key. Add it on the Research page."
            elif engine == "searxng" and not self._app.settings.current.research.searxng_url:
                why = "Needs the address of your server."
            out.append({"id": engine, "name": name, "about": about, "home": home, "needs_key": engine in ("tavily", "brave"), "available": not why, "reason": why})
        return out

    def order(self) -> list[str]:
        ready = [e["id"] for e in self.engines() if e["available"]]
        chosen = self._app.settings.current.research.engine
        if chosen == "auto":
            return ready
        return [chosen] if chosen in ready else []

    async def search(self, query: str, count: int = 6, recent: bool = False) -> tuple[str, list[dict[str, str]], list[str]]:
        """(name of the engine that answered, results, what went wrong before that)."""
        problems: list[str] = []
        order = self.order()
        if not order:
            chosen = next(e for e in self.engines() if e["id"] == self._app.settings.current.research.engine)
            raise ToolError(f"{chosen['name']} is chosen for web search but not ready: {chosen['reason']}")
        for engine in order:
            try:
                started = time.perf_counter()
                async with asyncio.timeout(20):
                    results = await getattr(self, f"_{engine}")(query, count, recent)
                self._app.metrics.record("search.ms", (time.perf_counter() - started) * 1000, engine=engine)
                results = [r for r in results if r["url"].startswith(("http://", "https://"))][:count]
                if results or engine == order[-1]:
                    return ENGINES[engine][0], results, problems
                problems.append(f"{ENGINES[engine][0]} found nothing")
            except httpx.HTTPStatusError as exc:
                code = exc.response.status_code
                why = {401: "the key was refused", 403: "the key was refused", 429: "its limit is used up for now", 432: "the monthly credits are used up", 433: "the paid limit is used up"}.get(code, f"it answered with status {code}")
                problems.append(f"{ENGINES[engine][0]}: {why}")
            except (httpx.HTTPError, TimeoutError, ValueError, KeyError) as exc:
                problems.append(f"{ENGINES[engine][0]} could not be reached ({type(exc).__name__})")
        raise ToolError("Web search did not work. " + "; ".join(problems) + ".")

    async def _json(self, method: str, url: str, **options: Any) -> dict[str, Any]:
        """The search services themselves. Their addresses come from the owner, never from a page."""
        base = self._app.settings.current.research.endpoints
        for engine, address in base.items():
            url = url.replace(f"{{{engine}}}", address.rstrip("/"))
        host = urlsplit(url).hostname
        async with guarded_client(self._app.settings.current.server.port, allow_private=lambda h: h == host, timeout=15) as http:
            answer = await http.request(method, url, **options)
            answer.raise_for_status()
            return answer.json()

    async def _tavily(self, query: str, count: int, recent: bool) -> list[dict[str, str]]:
        body: dict[str, Any] = {"query": query[:400], "max_results": count, "search_depth": "basic", "include_published_date": True}
        if recent:
            body["time_range"] = "month"
        data = await self._json("POST", "{tavily}/search", json=body, headers={"Authorization": f"Bearer {self._app.secrets.get('search:tavily')}"})
        return [{"title": r.get("title") or r["url"], "url": r["url"], "text": (r.get("content") or "")[:600], "published": r.get("published_date") or ""} for r in data.get("results", [])]

    async def _brave(self, query: str, count: int, recent: bool) -> list[dict[str, str]]:
        params = {"q": query[:400], "count": str(count), "text_decorations": "false", **({"freshness": "pm"} if recent else {})}
        data = await self._json("GET", "{brave}/res/v1/web/search", params=params, headers={"X-Subscription-Token": self._app.secrets.get("search:brave") or "", "Accept": "application/json"})
        return [{"title": _plain(r.get("title", "")), "url": r["url"], "text": _plain(" ".join([r.get("description", ""), *(r.get("extra_snippets") or [])[:2]]))[:600], "published": r.get("page_age") or r.get("age") or ""} for r in (data.get("web") or {}).get("results", [])]

    async def _searxng(self, query: str, count: int, recent: bool) -> list[dict[str, str]]:
        params = {"q": query[:400], "format": "json", **({"time_range": "month"} if recent else {})}
        data = await self._json("GET", self._app.settings.current.research.searxng_url.rstrip("/") + "/search", params=params)
        return [{"title": r.get("title") or r["url"], "url": r["url"], "text": _plain(r.get("content") or "")[:600], "published": r.get("publishedDate") or ""} for r in data.get("results", [])[:count]]

    async def _wikipedia(self, query: str, count: int, _recent: bool) -> list[dict[str, str]]:
        language = "hi" if re.search(r"[\u0900-\u097f]", query) else "en"
        site = self._app.settings.current.research.endpoints["wikipedia"].replace("{language}", language)
        data = await self._json("GET", f"{site}/w/api.php", params={"action": "query", "list": "search", "srsearch": query[:300], "srlimit": str(count), "format": "json", "utf8": "1"}, headers={"User-Agent": f"{AGENT} (one owner, low volume)"})
        return [{"title": r["title"], "url": f"{site}/wiki/{quote(r['title'].replace(' ', '_'))}", "text": _plain(r.get("snippet", "")), "published": (r.get("timestamp") or "")[:10]} for r in data["query"]["search"]]

    # -- reading ----------------------------------------------------------------------------------
    async def read(self, url: str) -> Page:
        address = self._app.url_policy.parse(url)
        now = time.monotonic()
        if (known := self._pages.get(address)) and now - known[0] < KEEP:
            return known[1]
        page = await self._load(address)
        self._pages[address] = (now, page)
        while len(self._pages) > 40:
            self._pages.popitem(last=False)
        return page

    async def _load(self, address: str) -> Page:
        host = urlsplit(address).hostname
        try:
            async with self.client(headers={"Accept": "text/html,application/xhtml+xml,application/pdf,text/plain;q=0.8,*/*;q=0.5", "Accept-Language": "en,hi;q=0.8"}) as http, http.stream("GET", address) as answer:
                if answer.status_code >= 400:
                    hint = " It may need a sign-in or block programs; browser_open shows it in a real browser." if answer.status_code in (401, 403, 429, 451, 503) else ""
                    raise ToolError(f"{host} answered with status {answer.status_code}.{hint}")
                kind = answer.headers.get("content-type", "").split(";")[0].strip().lower()
                data, cut = await read_limited(answer, MAX_PAGE)
                final, charset = str(answer.url), answer.charset_encoding
        except PolicyDenied:
            raise
        except httpx.TooManyRedirects as exc:
            raise ToolError(f"{host} keeps forwarding in circles.") from exc
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise ToolError(f"{host} could not be read ({type(exc).__name__}).") from exc
        if kind == "application/pdf" or data[:5] == b"%PDF-":
            if cut:
                raise ToolError(f"The PDF at {host} is too large to read here.")
            with tempfile.TemporaryDirectory(prefix="jarvis-web-") as tmp:
                file = Path(tmp) / "page.pdf"
                file.write_bytes(data)
                text = await asyncio.to_thread(extract_text, file, MAX_PAGE)
            return Page(final, urlsplit(final).path.rsplit("/", 1)[-1] or "PDF", text)
        if kind.startswith(("image/", "audio/", "video/")) or b"\x00" in data[:2000]:
            raise ToolError(f"{host} sent {kind or 'a binary file'}, which is not text.")
        source = _decode(data, charset)
        if "html" in kind or re.search(r"<(?:html|!doctype html|body)\b", source[:3000], re.I):
            page = await asyncio.to_thread(read_html, source, final)
            if len(page.text) < 200 and re.search(r"(?i)<div id=[\"'](?:root|app|__next)[\"']|enable javascript", source):
                page.text += "\n(This page builds its content with JavaScript. browser_open and browser_read can show it.)"
            return page
        return Page(final, urlsplit(final).path.rsplit("/", 1)[-1] or host or "", source[:400_000])

    # -- notes ------------------------------------------------------------------------------------
    def save(self, question: str, title: str, content: str, sources: list[dict[str, Any]]) -> dict[str, Any]:
        if self._app.secrets.contains_secret(content):
            raise ToolError("The note contains a key or password, so it was not saved.")
        row = {"id": new_id("note"), "question": question[:2000], "title": title.strip()[:200], "content": content.strip()[:100_000], "sources": dumps(sources), "created_at": time.time()}
        self._app.db.insert("research_notes", row)
        self._app.bus.publish("research.saved", id=row["id"], title=row["title"])
        return self.note(row["id"])

    def note(self, note_id: str) -> dict[str, Any]:
        row = self._app.db.one("SELECT * FROM research_notes WHERE id=?", (note_id,))
        if row is None:
            raise ToolError("There is no such note.")
        row["sources"] = json.loads(row["sources"] or "[]")
        return row

    def notes(self, text: str = "", limit: int = 100) -> list[dict[str, Any]]:
        """Newest first, or the ones that contain most of the words."""
        rows = self._app.db.query("SELECT * FROM research_notes ORDER BY created_at DESC LIMIT 1000")
        for row in rows:
            row["sources"] = json.loads(row["sources"] or "[]")
        if text and fts_query(text):
            wanted = [w for w in re.findall(r"[\w\u0900-\u097f]+", text.lower()) if len(w) > 2]
            scored = [(sum(w in f"{r['title']} {r['question']} {r['content']}".lower() for w in wanted), r) for r in rows]
            best = max((s for s, _ in scored), default=0)
            rows = [r for s, r in sorted(scored, key=lambda x: -x[0]) if s and s >= max(1, best * 0.6)]
        return rows[:limit]

    def forget(self, note_id: str) -> None:
        self.note(note_id)
        self._app.db.execute("DELETE FROM research_notes WHERE id=?", (note_id,))
        self._app.bus.publish("research.saved", id=note_id, title="")


def _plain(text: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", text)).split())


def _decode(data: bytes, charset: str | None) -> str:
    if not charset:
        found = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", data[:4000], re.I)
        charset = found[1].decode("ascii") if found else "utf-8"
    try:
        return data.decode(charset, "replace")
    except LookupError:
        return data.decode("utf-8", "replace")


def orders_in_hidden_text(page: Page) -> list[str]:
    """A page that hides instructions from its visitors is most likely an attack on assistants."""
    return warning_signs(page.hidden) if page.hidden else []


__all__ = ["ENGINES", "Research", "orders_in_hidden_text"]
