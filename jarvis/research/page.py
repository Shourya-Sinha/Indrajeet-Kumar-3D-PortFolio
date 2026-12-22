"""Readable text from a web page: the main part, without menus, scripts and anything a visitor would not see."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

_SILENT = {"script", "style", "noscript", "template", "svg", "canvas", "iframe", "object", "head", "datalist"}
_FRAME = {"nav", "footer", "aside", "header", "form", "button", "dialog", "menu"}
_MAIN = {"main", "article"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_BLOCK = {"p", "div", "section", "article", "main", "li", "ul", "ol", "tr", "table", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "dt", "dd", "figcaption", "br", "hr", "header", "footer", "nav", "aside", "form"}
_INVISIBLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?!\.)|opacity\s*:\s*0(?!\.)|(?:left|top|text-indent)\s*:\s*-\d{4,}", re.I)
# Class and id names that sites use for the frame around an article.
_NOISE = re.compile(r"(?:^|[\s_-])(?:cookie|consent|newsletter|subscribe|share|social|breadcrumb|sidebar|related|advert|promo|popup|modal|menu|navbar|comments?)(?:$|[\s_-])", re.I)


@dataclass(slots=True)
class Page:
    url: str
    title: str = ""
    text: str = ""
    description: str = ""
    published: str = ""
    language: str = ""
    links: list[tuple[str, str]] = field(default_factory=list)  # (text, address)
    hidden: str = ""  # text that is in the page but not shown to visitors


class _Reader(HTMLParser):
    def __init__(self, base: str) -> None:
        super().__init__(convert_charrefs=True)
        self.page = Page(base)
        self._base = base
        self._stack: list[tuple[str, str]] = []  # (tag, what it means for the text inside)
        self._blocks: list[tuple[str, bool, bool]] = []  # (text, inside the main part, part of the frame)
        self._now: list[str] = []
        self._hidden: list[str] = []
        self._title: list[str] = []
        self._link: tuple[str, list[str]] | None = None
        self._cells = 0

    def _marks(self) -> set[str]:
        return {mark for _, mark in self._stack if mark}

    def _flush(self, prefix: str = "") -> None:
        text = "".join(self._now)
        self._now = []
        inside_pre = any(tag == "pre" for tag, _ in self._stack)
        text = text.strip("\n") if inside_pre else " ".join(text.split())
        if text.strip():
            marks = self._marks()
            self._blocks.append((prefix + text, "main" in marks, "frame" in marks))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "base" and a.get("href"):
            self._base = urljoin(self._base, a["href"])
        if tag == "html":
            self.page.language = a.get("lang", "")[:10]
        if tag == "meta":
            name, content = (a.get("property") or a.get("name") or "").lower(), a.get("content", "").strip()
            if name in ("og:title", "twitter:title") and content and not self.page.title:
                self.page.title = content
            elif name in ("description", "og:description") and content and not self.page.description:
                self.page.description = content[:500]
            elif name in ("article:published_time", "date", "datepublished", "pubdate") and not self.page.published:
                self.page.published = content[:10]
        if tag == "time" and a.get("datetime") and not self.page.published:
            self.page.published = a["datetime"][:10]
        if tag in _BLOCK:
            self._flush(self._prefix())
        if tag in ("td", "th"):
            if self._cells and self._now:
                self._now.append(" | ")
            self._cells += 1
        if tag == "tr":
            self._cells = 0
        if tag == "img" and a.get("alt", "").strip() and len(a["alt"]) > 15:
            self._now.append(f" [Image: {a['alt'].strip()[:200]}] ")
        if tag in _VOID:
            return
        marks = self._marks()
        shape = f"{a.get('class', '')} {a.get('id', '')} {a.get('role', '')}"
        if tag in _SILENT:
            mark = "silent"
        elif "hidden" in a or a.get("aria-hidden", "").lower() == "true" or _INVISIBLE.search(a.get("style", "")):
            mark = "hidden"
        elif tag in _MAIN or a.get("role") == "main":
            mark = "main"
        elif (tag in _FRAME and "main" not in marks) or tag in ("nav", "form") or (tag == "aside" and not re.search(r"(?i)note|tip|warning|info|callout|caution", shape)) or (tag in ("div", "section", "ul", "aside") and _NOISE.search(shape)):
            mark = "frame"
        else:
            mark = ""
        self._stack.append((tag, mark))
        if tag == "a" and a.get("href"):
            self._link = (a["href"], [])

    def _prefix(self) -> str:
        tags = [tag for tag, _ in self._stack[-4:]]
        for tag in reversed(tags):
            if re.fullmatch(r"h[1-6]", tag):
                return "#" * min(int(tag[1]) + 1, 4) + " "
            if tag == "li":
                return "- "
        return ""

    def handle_endtag(self, tag: str) -> None:
        if tag in _BLOCK:
            self._flush(self._prefix())
        if tag == "a" and self._link:
            href, text = self._link
            self._link = None
            marks = self._marks()
            address = urljoin(self._base, href)
            words = " ".join("".join(text).split())
            if words and address.startswith(("http://", "https://")) and not marks & {"silent", "hidden", "frame"}:
                self.page.links.append((words[:160], address.split("#")[0]))
        for at in range(len(self._stack) - 1, max(-1, len(self._stack) - 25), -1):
            if self._stack[at][0] == tag:  # unclosed tags in between end here too
                del self._stack[at:]
                break

    def handle_data(self, data: str) -> None:
        if (self._stack and self._stack[-1][0] == "title") or (len(self._stack) > 1 and any(t == "title" for t, _ in self._stack)):
            self._title.append(data)
            return
        marks = self._marks()
        if "silent" in marks:
            return
        if "hidden" in marks:
            self._hidden.append(data)
            return
        self._now.append(data)
        if self._link:
            self._link[1].append(data)

    def finish(self) -> Page:
        self._flush(self._prefix())
        page = self.page
        page.title = " ".join("".join(self._title).split())[:300] or page.title[:300]
        whole = [t for t, _, _ in self._blocks]
        plain = [t for t, _, frame in self._blocks if not frame]
        main = [t for t, inside, frame in self._blocks if inside and not frame]
        chosen = plain if sum(map(len, plain)) >= 200 else whole
        if sum(map(len, main)) >= max(400, sum(map(len, plain)) * 0.25):
            chosen = main
        lines = [t for i, t in enumerate(chosen) if i == 0 or t != chosen[i - 1]]
        page.text = re.sub(r"\n{3,}", "\n\n", "\n".join(("\n" + t) if t.startswith("#") else t for t in lines)).strip()
        page.hidden = " ".join(" ".join(self._hidden).split())[:5000]
        seen: set[str] = set()
        page.links = [(t, u) for t, u in page.links if urlsplit(u).hostname and not (u in seen or seen.add(u))][:80]
        return page


def read_html(source: str, url: str) -> Page:
    reader = _Reader(url)
    try:
        reader.feed(re.sub(r"(?s)<!--.*?-->", "", source[:3_000_000]))
        reader.close()
    except (AssertionError, ValueError):
        pass  # broken markup: keep what was read so far
    return reader.finish()
