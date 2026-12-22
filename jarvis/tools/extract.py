"""Plain text from common document types, with size limits against decompression bombs."""

from __future__ import annotations

import html
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from .base import ToolError

MAX_MEMBER = 40_000_000
TEXT_TYPES = {
    ".txt", ".md", ".markdown", ".rst", ".log", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
    ".xml", ".html", ".htm", ".css", ".scss", ".less", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".vue", ".svelte", ".py", ".pyi", ".java",
    ".kt", ".kts", ".gradle", ".c", ".h", ".cpp", ".cc", ".hpp", ".cs", ".go", ".rs", ".rb", ".php", ".dart", ".swift", ".sh", ".bash", ".ps1",
    ".psm1", ".bat", ".cmd", ".sql", ".graphql", ".proto", ".tf", ".hcl", ".properties", ".dockerfile", ".env.example", ".tex", ".srt",
}  # fmt: skip
DOCUMENT_TYPES = {".pdf", ".docx", ".xlsx", ".pptx"}


def is_binary(sample: bytes) -> bool:
    if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False  # UTF-16 text, which PowerShell and Notepad write
    return b"\x00" in sample


def decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _xml(archive: zipfile.ZipFile, name: str) -> ElementTree.Element:
    if archive.getinfo(name).file_size > MAX_MEMBER:
        raise ToolError("The document is too large to read safely.")
    data = archive.read(name)
    if b"<!DOCTYPE" in data[:2000] or b"<!ENTITY" in data:
        raise ToolError("The document contains XML entities, which are not allowed.")
    return ElementTree.fromstring(data)  # noqa: S314  (entities rejected above)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _docx(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        lines = []
        for para in _xml(archive, "word/document.xml").iter():
            if _local(para.tag) == "p":
                lines.append("".join(t.text or "" for t in para.iter() if _local(t.tag) == "t"))
        return "\n".join(lines)


def _pptx(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        slides = sorted((n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[0]))
        out = []
        for number, name in enumerate(slides, 1):
            text = " ".join(t.text or "" for t in _xml(archive, name).iter() if _local(t.tag) == "t")
            out.append(f"[Slide {number}] {text}")
        return "\n".join(out)


def _xlsx(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            for item in _xml(archive, "xl/sharedStrings.xml"):
                shared.append("".join(t.text or "" for t in item.iter() if _local(t.tag) == "t"))
        out = []
        for name in sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)):
            out.append(f"[{name.rsplit('/', 1)[-1][:-4]}]")
            for row in _xml(archive, name).iter():
                if _local(row.tag) != "row":
                    continue
                cells = []
                for cell in row:
                    value = next((c.text for c in cell.iter() if _local(c.tag) in ("v", "t") and c.text), "")
                    cells.append(shared[int(value)] if cell.get("t") == "s" and value.isdigit() and int(value) < len(shared) else value)
                out.append("\t".join(cells))
                if len(out) > 5000:
                    return "\n".join(out)
        return "\n".join(out)


def _pdf(path: Path) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ToolError("The PDF is protected with a password.")
        return "\n\n".join(f"[Page {i}]\n{page.extract_text() or ''}" for i, page in enumerate(reader.pages[:300], 1))
    except PyPdfError as exc:
        raise ToolError(f"The PDF could not be read: {exc}") from exc


def html_to_text(source: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript|template|svg)\b.*?</\1>", " ", source)
    text = re.sub(r"(?is)<!--.*?-->", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</(?:p|div|li|tr|h[1-6]|section|article)>", "\n", text)
    text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", text))
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t\r\f\v]+", " ", text)).strip()


def extract_text(path: Path, max_bytes: int) -> str:
    suffix = path.suffix.lower()
    size = path.stat().st_size
    readers = {".pdf": _pdf, ".docx": _docx, ".xlsx": _xlsx, ".pptx": _pptx}
    if suffix in readers:
        if size > max(max_bytes, 50_000_000):
            raise ToolError(f"{path.name} is too large ({size / 1e6:.0f} MB).")
        try:
            return readers[suffix](path)
        except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
            raise ToolError(f"{path.name} is damaged or not a real {suffix[1:].upper()} file.") from exc
    with path.open("rb") as fh:
        data = fh.read(max_bytes + 1)
    if is_binary(data[:8192]):
        raise ToolError(f"{path.name} is a binary file, so there is no text to read.")
    return decode(data[:max_bytes])
