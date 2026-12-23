"""Plain text from common document types, with size limits against decompression bombs."""

from __future__ import annotations

import re
import zipfile
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

from .base import ToolError

MAX_MEMBER, MAX_TOTAL = 40_000_000, 200_000_000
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


def encoding_of(data: bytes, cut: bool = False) -> str:
    """`cut`: this is only the beginning of the file, so the last letter may be incomplete."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    if data.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"  # Excel needs the mark to read Hindi in a CSV file
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return "utf-8" if cut and len(data) - exc.start < 4 and exc.reason == "unexpected end of data" else "cp1252"
    return "utf-8"


def decode(data: bytes, cut: bool = False) -> str:
    return data.decode(encoding_of(data, cut), errors="replace")


def _xml(archive: zipfile.ZipFile, name: str) -> ElementTree.Element:
    if archive.getinfo(name).file_size > MAX_MEMBER:
        raise ToolError("The document is too large to read safely.")
    data = archive.read(name)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data or b"\x00" in data[:200]:  # office programs write none of these; the last is UTF-16, where the others would hide
        raise ToolError("The document contains XML entities, which are not allowed.")
    return ElementTree.fromstring(data)  # noqa: S314  (entities rejected above)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _open(path: Path) -> zipfile.ZipFile:
    archive = zipfile.ZipFile(path)
    if sum(i.file_size for i in archive.infolist() if i.filename.endswith((".xml", ".rels"))) > MAX_TOTAL:
        archive.close()
        raise ToolError("The document is too large to read safely.")
    return archive


def _paragraphs(node: ElementTree.Element) -> Iterator[str]:
    for child in node:
        tag = _local(child.tag)
        if tag == "Fallback":  # the text of a drawing once more, for old programs
            continue
        if tag == "p":
            yield _paragraph(child)
        yield from _paragraphs(child)


def _paragraph(node: ElementTree.Element) -> str:
    out = []
    for child in node:
        tag = _local(child.tag)
        if tag in ("p", "pPr", "Fallback"):  # a paragraph inside, as in a text box, comes on its own
            continue
        out.append(child.text or "" if tag == "t" else {"tab": "\t", "br": "\n", "cr": "\n"}.get(tag) or _paragraph(child))
    return "".join(out)


def _docx(path: Path) -> str:
    with _open(path) as archive:
        return "\n".join(_paragraphs(_xml(archive, "word/document.xml")))


def _pptx(path: Path) -> str:
    with _open(path) as archive:
        slides = sorted((n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=_number)
        return "\n".join(f"[Slide {number}] " + "\n".join(line for line in _paragraphs(_xml(archive, name)) if line.strip()) for number, name in enumerate(slides, 1))


def _number(name: str) -> int:
    return int(re.findall(r"\d+", name)[-1])


def _sheets(archive: zipfile.ZipFile) -> tuple[list[tuple[str, str]], datetime]:
    """(name and file of each table in the order of the workbook, the day its dates count from)."""
    known = set(archive.namelist())
    files = sorted((n for n in known if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)), key=_number)
    plain, zero = [(f"sheet{_number(n)}", n) for n in files], datetime(1899, 12, 30)
    if not {"xl/workbook.xml", "xl/_rels/workbook.xml.rels"} <= known:
        return plain, zero
    book = _xml(archive, "xl/workbook.xml")
    if any(_local(e.tag) == "workbookPr" and e.get("date1904") in ("1", "true") for e in book):
        zero = datetime(1904, 1, 1)
    places = {r.get("Id"): r.get("Target", "") for r in _xml(archive, "xl/_rels/workbook.xml.rels")}
    named = []
    for sheet in (e for e in book.iter() if _local(e.tag) == "sheet"):
        target = places.get(next((v for k, v in sheet.items() if _local(k) == "id"), ""), "")
        file = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
        if file in known:
            named.append((sheet.get("name", "") + (" (hidden)" if sheet.get("state", "visible") != "visible" else ""), file))
    return named or plain, zero


def _date_styles(archive: zipfile.ZipFile) -> set[str]:
    """Numbers of the cell styles that show a number as a date or a time."""
    if "xl/styles.xml" not in archive.namelist():
        return set()
    root = _xml(archive, "xl/styles.xml")
    own = {e.get("numFmtId"): re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", e.get("formatCode", "")) for e in root.iter() if _local(e.tag) == "numFmt"}
    dates = {str(n) for n in (*range(14, 23), *range(45, 48))} | {i for i, code in own.items() if i and re.search(r"[ymdhs]", code, re.I) and "general" not in code.lower()}
    styles = next((e for e in root if _local(e.tag) == "cellXfs"), [])
    return {str(n) for n, style in enumerate(styles) if style.get("numFmtId") in dates}


def _moment(value: str, zero: datetime) -> str:
    try:
        days = float(value)
        at = zero + timedelta(seconds=round(days * 86400))
    except (ValueError, OverflowError):
        return value
    return f"{at:%H:%M}" if 0 <= days < 1 else f"{at:%Y-%m-%d}" if at.hour == at.minute == at.second == 0 else f"{at:%Y-%m-%d %H:%M}"


def _xlsx(path: Path) -> str:
    with _open(path) as archive:
        shared = ["".join(t.text or "" for t in item.iter() if _local(t.tag) == "t") for item in _xml(archive, "xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in archive.namelist() else []
        sheets, zero = _sheets(archive)
        dates = _date_styles(archive)
        out = []
        for title, name in sheets:
            out.append(f"[{title}]")
            for row in (e for e in _xml(archive, name).iter() if _local(e.tag) == "row"):
                cells: dict[int, str] = {}
                for cell in row:
                    letters = re.match(r"[A-Z]+", cell.get("r", ""))
                    column = sum((ord(c) - 64) * 26**i for i, c in enumerate(reversed(letters[0]))) - 1 if letters else max(cells, default=-1) + 1
                    kind, value = cell.get("t", ""), "".join(c.text or "" for c in cell.iter() if _local(c.tag) in ("v", "t"))
                    if kind == "s" and value.isdigit() and int(value) < len(shared):
                        value = shared[int(value)]
                    elif kind == "b":
                        value = "TRUE" if value == "1" else "FALSE"
                    elif kind in ("", "n") and cell.get("s") in dates:
                        value = _moment(value, zero)
                    if value and column < 500:
                        cells[column] = value.replace("\t", " ").replace("\n", " ")
                if cells:  # an empty cell stays an empty column, so the numbers stand below their headings
                    out.append("\t".join(cells.get(i, "") for i in range(max(cells) + 1)))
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
    return decode(data[:max_bytes], cut=len(data) > max_bytes)
