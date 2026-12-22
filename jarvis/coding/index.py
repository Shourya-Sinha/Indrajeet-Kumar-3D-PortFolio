"""A local index of a project's code: files, symbols and searchable text. Updated in small steps."""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from ..core.db import Database
from ..core.process import clean_env
from ..memory.store import words
from ..tools.extract import decode, is_binary
from ..tools.files import SKIP_DIRS

LANGUAGES = {
    ".py": "Python", ".pyi": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".mts": "TypeScript",
    ".vue": "Vue", ".svelte": "Svelte", ".astro": "Astro", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".groovy": "Groovy", ".gradle": "Groovy", ".dart": "Dart", ".c": "C", ".h": "C",
    ".cc": "C++", ".cpp": "C++", ".cxx": "C++", ".hpp": "C++", ".hh": "C++", ".cs": "C#", ".go": "Go", ".rs": "Rust", ".php": "PHP", ".rb": "Ruby", ".swift": "Swift", ".sql": "SQL",
    ".prisma": "Prisma", ".graphql": "GraphQL", ".gql": "GraphQL", ".proto": "Protobuf", ".html": "HTML", ".jinja": "HTML", ".css": "CSS", ".scss": "CSS", ".less": "CSS", ".json": "JSON", ".yaml": "YAML",
    ".yml": "YAML", ".toml": "TOML", ".xml": "XML", ".properties": "Properties", ".ini": "INI", ".cfg": "INI", ".conf": "Config", ".sh": "Shell", ".bash": "Shell", ".ps1": "PowerShell", ".bat": "Batch",
    ".tf": "Terraform", ".md": "Markdown", ".rst": "Text", ".txt": "Text",
}  # fmt: skip
NAMES = {"dockerfile": "Dockerfile", "makefile": "Makefile", "jenkinsfile": "Groovy", "cmakelists.txt": "CMake", "procfile": "Config", "gemfile": "Ruby"}
_NOISE = re.compile(r"(?:^|/)(?:package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|yarn\.lock|poetry\.lock|uv\.lock|cargo\.lock|composer\.lock|.*\.min\.(?:js|css)|.*\.map|.*\.snap)$", re.I)
MAX_FILES, MAX_BYTES, CHUNK = 20_000, 600_000, 50
# Split names, so "user service" finds UserService. Kept behind a marker and never shown.
_HIDDEN = "\n\x1f"

_WORD = r"[A-Za-z_$][\w$]*"
_SYMBOLS: dict[str, list[tuple[str, re.Pattern[str]]]] = {
    lang: [(kind, re.compile(pattern, re.M)) for kind, pattern in rules]
    for lang, rules in {
        "JavaScript": [
            ("class", rf"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+({_WORD})"), ("function", rf"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*({_WORD})"),
            ("function", rf"^\s*(?:export\s+)?(?:const|let|var)\s+({_WORD})\s*(?::[^=\n]+)?=\s*(?:async\s*)?(?:\([^)\n]*\)|{_WORD})\s*(?::[^=\n]+)?=>"),
            ("type", rf"^\s*(?:export\s+)?(?:declare\s+)?(?:interface|type|enum)\s+({_WORD})"),
            ("method", rf"^\s+(?:public\s+|private\s+|protected\s+|static\s+|async\s+|readonly\s+)*(?!if\b|for\b|while\b|switch\b|catch\b|return\b|function\b)({_WORD})\s*\([^)\n;]*\)\s*(?::\s*[^{{\n;]+)?\{{"),
            ("route", r"^\s*(?:app|router|server)\.(?:get|post|put|patch|delete|use)\(\s*[\"'`]([^\"'`]+)"),
        ],
        "Java": [
            ("class", rf"^\s*(?:@\w+(?:\([^)]*\))?\s*)*(?:public\s+|private\s+|protected\s+|static\s+|final\s+|abstract\s+|sealed\s+)*(?:class|interface|enum|record)\s+({_WORD})"),
            ("method", rf"^\s+(?:public\s+|private\s+|protected\s+)(?:static\s+|final\s+|synchronized\s+|abstract\s+)*(?:<[^>]+>\s+)?[\w<>\[\],.? ]+?\s+({_WORD})\s*\([^)\n]*\)"),
            ("route", r"@(?:Get|Post|Put|Patch|Delete|Request)Mapping\(\s*(?:value\s*=\s*|path\s*=\s*)?\{?\s*\"([^\"]+)"),
        ],
        "Kotlin": [("class", rf"^\s*(?:\w+\s+)*(?:class|interface|object)\s+({_WORD})"), ("function", rf"^\s*(?:\w+\s+)*fun\s+(?:<[^>]+>\s+)?(?:[\w.]+\.)?({_WORD})\s*\(")],
        "Dart": [("class", rf"^\s*(?:abstract\s+|base\s+|final\s+|sealed\s+)*(?:class|mixin|enum|extension)\s+({_WORD})"), ("method", rf"^\s*(?:static\s+|@override\s+)*(?:Future<[^>]*>|Stream<[^>]*>|void|Widget|[A-Z]\w*(?:<[^>]*>)?\??|int|double|bool|String)\s+({_WORD})\s*\([^;\n]*\)\s*(?:async\s*)?(?:\{{|=>)")],
        "C": [("type", rf"^\s*(?:typedef\s+)?(?:struct|enum|union|class|namespace)\s+({_WORD})"), ("function", rf"^(?!\s*(?:if|for|while|switch|return|else)\b)[\w:<>,&*~\s]+?[\s&*]((?:{_WORD}::)?~?{_WORD})\s*\([^;{{}}]*\)\s*(?:const\s*)?(?:noexcept\s*)?(?:override\s*)?\{{")],
        "C#": [("class", rf"^\s*(?:\[[^\]]*\]\s*)*(?:public\s+|private\s+|protected\s+|internal\s+|static\s+|sealed\s+|abstract\s+|partial\s+)*(?:class|interface|enum|record|struct)\s+({_WORD})"), ("method", rf"^\s+(?:public\s+|private\s+|protected\s+|internal\s+)(?:static\s+|async\s+|virtual\s+|override\s+)*[\w<>\[\],.? ]+?\s+({_WORD})\s*\([^)\n]*\)")],
        "Go": [("function", rf"^func\s+(?:\([^)]*\)\s*)?({_WORD})\s*[\(\[]"), ("type", rf"^type\s+({_WORD})\s+(?:struct|interface|func|\w)")],
        "Rust": [("function", rf"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+|const\s+|unsafe\s+)*fn\s+({_WORD})"), ("type", rf"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait|type|mod)\s+({_WORD})")],
        "PHP": [("class", rf"^\s*(?:abstract\s+|final\s+)*(?:class|interface|trait|enum)\s+({_WORD})"), ("function", rf"^\s*(?:public\s+|private\s+|protected\s+|static\s+)*function\s+&?({_WORD})")],
        "Ruby": [("class", r"^\s*(?:class|module)\s+([\w:]+)"), ("function", r"^\s*def\s+(?:self\.)?([\w?!=]+)")],
        "SQL": [("table", r"(?i)^\s*create\s+(?:or\s+replace\s+)?(?:table|view|function|procedure|index|trigger)\s+(?:if\s+not\s+exists\s+)?[\"`\[]?([\w.]+)")],
        "Prisma": [("type", r"^\s*(?:model|enum|type)\s+(\w+)")],
        "Terraform": [("resource", r"^(?:resource|module|variable|output|data)\s+(\"[^\"]+\"(?:\s+\"[^\"]+\")?)")],
    }.items()
}  # fmt: skip
for _alias, _source in (("TypeScript", "JavaScript"), ("Vue", "JavaScript"), ("Svelte", "JavaScript"), ("C++", "C"), ("Groovy", "Java")):
    _SYMBOLS[_alias] = _SYMBOLS[_source]


def language_of(path: str) -> str:
    name = path.rsplit("/", 1)[-1].lower()
    if name in NAMES or name.startswith("dockerfile"):
        return NAMES.get(name, "Dockerfile")
    return LANGUAGES.get(os.path.splitext(name)[1], "")


def symbols_of(text: str, language: str) -> list[tuple[str, str, int]]:
    """(name, kind, line)."""
    if language == "Python":
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            return [(m[2], "class" if m[1] == "class" else "function", text.count("\n", 0, m.start()) + 1) for m in re.finditer(r"^\s*(?:async\s+)?(def|class)\s+(\w+)", text, re.M)]
        out: list[tuple[str, str, int]] = []

        def visit(node: ast.AST, inside: bool) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.ClassDef):
                    out.append((child.name, "class", child.lineno))
                    visit(child, True)
                elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                    out.append((child.name, "method" if inside else "function", child.lineno))
                    visit(child, False)
                elif isinstance(child, ast.If | ast.Try | ast.With):
                    visit(child, inside)

        visit(tree, False)
        return out
    found = {}
    for kind, pattern in _SYMBOLS.get(language, []):
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start(1)) + 1
            found.setdefault((match[1].strip('"'), line), kind)
    return [(name, kind, line) for (name, line), kind in found.items()]


def split_names(text: str) -> str:
    """'getUserName' -> 'get user name', for every name in the text that has several parts."""
    parts: set[str] = set()
    for name in set(re.findall(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+|[a-z]+[A-Z]\w*|[A-Z][a-z]+[A-Z]\w*", text)):
        parts.update(p.lower() for p in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name) if len(p) > 1)
    return " ".join(sorted(parts))


def list_files(root: Path) -> list[str]:
    """Relative paths. In a git repository the ignore rules of the project decide."""
    if (root / ".git").exists() and (git := shutil.which("git")):
        done = subprocess.run([git, "-c", "core.quotepath=off", "-c", "core.fsmonitor=false", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root, capture_output=True, timeout=60, check=False, env=clean_env(), stdin=subprocess.DEVNULL, creationflags=0x08000000 if os.name == "nt" else 0)
        if done.returncode == 0:
            names = [n for n in done.stdout.decode("utf-8", "replace").split("\0") if n]
            return [n for n in dict.fromkeys(names) if not any(part.lower() in SKIP_DIRS for part in n.split("/")[:-1])]
    out = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS and (not d.startswith(".") or d == ".github"))
        out += [Path(base, f).relative_to(root).as_posix() for f in sorted(files)]
        if len(out) > MAX_FILES * 3:
            break
    return out


class CodeIndex:
    def __init__(self, db: Database, protected: Callable[[str], bool]) -> None:
        self._db = db
        self._protected = protected  # key and credential files never enter the index

    def update(self, project_id: str, root: Path) -> dict[str, Any]:
        """Bring the index up to date. Only changed files are read."""
        started = time.perf_counter()
        known = {r["path"]: r for r in self._db.query("SELECT id, path, size, mtime FROM code_files WHERE project_id=?", (project_id,))}
        seen: set[str] = set()
        changed = 0
        batch: list[tuple[str, str, os.stat_result, str]] = []
        for path in list_files(root):
            language = language_of(path)
            if not language or _NOISE.search(path) or self._protected(path):
                continue
            file = root / path
            try:
                stat = file.stat()
                if not file.is_file() or file.is_symlink() or stat.st_size > MAX_BYTES:
                    continue
                seen.add(path)
                if path in known and (known[path]["size"], known[path]["mtime"]) == (stat.st_size, stat.st_mtime):
                    continue
                data = file.read_bytes()
            except OSError:
                continue
            if is_binary(data[:4096]):
                seen.discard(path)
                continue
            batch.append((path, language, stat, decode(data).replace("\r\n", "\n")))
            changed += 1
            if len(batch) >= 100:
                self._store(project_id, batch, known)
                batch = []
            if len(seen) >= MAX_FILES:
                break
        self._store(project_id, batch, known)
        gone = [known[p]["id"] for p in known if p not in seen]
        if gone:
            with self._db.tx() as conn:
                for file_id in gone:
                    self._drop(conn, file_id)
        self._db.update("projects", project_id, indexed_at=time.time())
        counts = self._db.query("SELECT language, count(*) files, sum(lines) lines FROM code_files WHERE project_id=? GROUP BY language ORDER BY lines DESC", (project_id,))
        return {"files": len(seen), "changed": changed, "removed": len(gone), "languages": counts, "ms": round((time.perf_counter() - started) * 1000)}

    @staticmethod
    def _drop(conn: Any, file_id: int) -> None:
        conn.execute("DELETE FROM symbols WHERE file_id=?", (file_id,))
        conn.execute("DELETE FROM code_chunks WHERE file_id=?", (file_id,))
        conn.execute("DELETE FROM code_files WHERE id=?", (file_id,))

    def _store(self, project_id: str, batch: list[tuple[str, str, os.stat_result, str]], known: dict[str, Any]) -> None:
        if not batch:
            return
        prepared = [(p, lang, stat, text, symbols_of(text, lang)) for p, lang, stat, text in batch]
        with self._db.tx() as conn:
            for path, language, stat, text, symbols in prepared:
                if path in known:
                    self._drop(conn, known[path]["id"])
                lines = text.split("\n")
                file_id = conn.execute("INSERT INTO code_files(project_id,path,language,size,mtime,lines) VALUES(?,?,?,?,?,?)", (project_id, path, language, stat.st_size, stat.st_mtime, len(lines))).lastrowid
                conn.executemany("INSERT INTO symbols(project_id,file_id,name,kind,line) VALUES(?,?,?,?,?)", [(project_id, file_id, name[:200], kind, line) for name, kind, line in symbols])
                for start in range(0, len(lines), CHUNK):
                    body = "\n".join(line[:1000] for line in lines[start : start + CHUNK])
                    if body.strip():
                        conn.execute("INSERT INTO code_chunks(project_id,file_id,path,start_line,body) VALUES(?,?,?,?,?)", (project_id, file_id, path, start + 1, body + _HIDDEN + split_names(body)))

    def remove(self, project_id: str) -> None:
        with self._db.tx() as conn:
            for table in ("symbols", "code_chunks", "code_files"):
                conn.execute(f"DELETE FROM {table} WHERE project_id=?", (project_id,))

    # -- searching ----------------------------------------------------------------------------
    def symbols(self, project_id: str, name: str, limit: int = 30) -> list[dict[str, Any]]:
        sql = "SELECT s.name, s.kind, s.line, f.path FROM symbols s JOIN code_files f ON f.id=s.file_id WHERE s.project_id=? AND s.name {} ORDER BY length(s.name), f.path LIMIT ?"
        escaped = re.sub(r"([\\%_])", r"\\\1", name)
        for test, value in (("= ?", name), ("LIKE ? ESCAPE '\\'", f"{escaped}%"), ("LIKE ? ESCAPE '\\'", f"%{escaped}%")):
            if rows := self._db.query(sql.format(test), (project_id, value, limit)):
                return rows
        joined = "".join(words(name))
        return self._db.query(sql.format("LIKE ?"), (project_id, f"%{joined}%", limit)) if joined and joined != name.lower() else []

    def files(self, project_id: str, name: str, limit: int = 40) -> list[dict[str, Any]]:
        parts = [re.sub(r"([\\%_])", r"\\\1", w) for w in name.replace("\\", "/").split()]
        where = " AND ".join("path LIKE ? ESCAPE '\\'" for _ in parts) or "1"
        return self._db.query(f"SELECT path, language, lines, size FROM code_files WHERE project_id=? AND {where} ORDER BY length(path) LIMIT ?", (project_id, *(f"%{w}%" for w in parts), limit))

    def text(self, project_id: str, query: str, limit: int = 40, folder: str = "") -> list[dict[str, Any]]:
        """Exact text first; when that finds little, the passages that fit the words best."""
        needle, hits = query.strip().lower(), []
        where = " AND path LIKE ?" if folder else ""
        extra = (folder.strip("/") + "/%",) if folder else ()
        for row in self._db.query(f"SELECT path, start_line, body FROM code_chunks WHERE project_id=? AND instr(lower(body), ?){where} ORDER BY path, start_line LIMIT 400", (project_id, needle, *extra)):
            for offset, line in enumerate(_visible(row["body"])):
                if needle in line.lower():
                    hits.append({"path": row["path"], "line": row["start_line"] + offset, "text": line.strip()[:220]})
            if len(hits) >= limit:
                return hits[:limit]
        wanted = [w for w in dict.fromkeys(words(query)) if len(w) > 2][:8]
        if len(hits) >= 5 or not wanted:
            return hits
        terms = " OR ".join(f'"{stem(w)}"*' for w in wanted)
        listed = {(h["path"], h["line"]) for h in hits}
        rows = self._db.query(f"SELECT path, start_line, body FROM code_chunks WHERE code_chunks MATCH ? AND project_id=?{where} ORDER BY bm25(code_chunks, 0, 0, 4.0, 0, 1.0) LIMIT 60", (f"{{path body}}: ({terms})", project_id, *extra))
        stems = [stem(w) for w in wanted]
        for row in rows:
            in_path = sum(s in row["path"].lower() for s in stems)
            best = sorted(((sum(s in line.lower() for s in stems), -i, line) for i, line in enumerate(_visible(row["body"])) if line.strip()), reverse=True)[:2]
            for score, minus, line in best:
                spot = (row["path"], row["start_line"] - minus)
                if (score or in_path) and spot not in listed:
                    listed.add(spot)
                    hits.append({"path": spot[0], "line": spot[1], "text": line.strip()[:220]})
        return hits[:limit]


def stem(word: str) -> str:
    """'authentication', 'authenticated' and 'authenticate' share 'authentic'; good enough for finding code."""
    for ending in ("ications", "ication", "ations", "ation", "ating", "ings", "ing", "ated", "ies", "ers", "er", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def _visible(body: str) -> Iterable[str]:
    return body.split(_HIDDEN, 1)[0].split("\n")
