"""Facts for a code review: the diff with line numbers, and patterns worth a second look.

The patterns only point at places. Whether something is a problem is decided by reading the code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

FOCUS = ("bugs", "performance", "queries", "security")


@dataclass(frozen=True, slots=True)
class Hint:
    focus: str
    languages: str  # "" for all
    pattern: re.Pattern[str]
    message: str


def _h(focus: str, languages: str, pattern: str, message: str) -> Hint:
    return Hint(focus, languages, re.compile(pattern), message)


HINTS = [
    _h("bugs", "Python", r"^\s*except\s*:\s*$", "catches everything, even Ctrl+C"),
    _h("bugs", "Python", r"def \w+\([^)]*=\s*(?:\[\]|\{\}|set\(\))", "mutable default argument is shared between calls"),
    _h("bugs", "Python", r"[=!]= None\b", "compare with 'is None'"),
    _h("bugs", "Python", r"^\s*(?:breakpoint\(\)|import pdb)", "debugging code"),
    _h("bugs", "JavaScript TypeScript Vue Svelte", r"^\s*debugger;?|console\.log\(", "debugging output"),
    _h("bugs", "JavaScript TypeScript Vue Svelte", r"\b(?:describe|it|test)\.only\(", "only this test runs; the others are skipped"),
    _h("bugs", "JavaScript TypeScript Java Kotlin C# Dart PHP", r"catch\s*(?:\([^)]*\))?\s*\{\s*\}", "an error is swallowed silently"),
    _h("bugs", "Java", r"[=!]=\s*\"", "compares string identity, use equals"),
    _h("bugs", "Java C# C C++ JavaScript TypeScript", r"\bif\s*\(\s*\w+\s*=\s*[^=]", "assignment inside a condition"),
    _h("bugs", "", r"\b(?:TODO|FIXME|XXX|HACK)\b", "unfinished work"),
    _h("bugs", "", r"^(?:<{7}|>{7}|={7})(?:\s|$)", "merge conflict marker"),
    _h("performance", "Python", r"^\s*(?:time\.sleep|requests\.\w+)\(", "blocks the event loop if this runs in async code"),
    _h("performance", "JavaScript TypeScript", r"JSON\.parse\(\s*JSON\.stringify\(", "slow deep copy, consider structuredClone"),
    _h("performance", "JavaScript TypeScript", r"\b(?:read|write|exists|readdir)\w*Sync\(", "blocks the server while it runs"),
    _h("performance", "JavaScript TypeScript", r"useEffect\(\s*(?:async\s*)?\(\)\s*=>\s*\{[^}]*\}\s*\)", "effect without dependencies runs after every render"),
    _h("performance", "Java", r"FetchType\.EAGER", "loads the relation every time, needed or not"),
    _h("performance", "Java", r"\.findAll\(\)", "loads the whole table; use paging"),
    _h("performance", "Python", r"\blen\(\s*\w+\.objects\.", "loads all rows to count them; use .count()"),
    _h("queries", "", r"(?i)\bselect\s+\*\s+from\b", "reads every column"),
    _h("queries", "", r"(?i)\blike\s+['\"]%", "a leading wildcard cannot use an index"),
    _h("queries", "", r"(?i)\border\s+by\s+rand(?:om)?\(\)", "sorts the whole table at random"),
    _h("queries", "", r"(?i)\boffset\s+(?::|\$|\?|\d{4,})", "large offsets read and discard rows; page by key instead"),
    _h("queries", "", r"(?i)\bnot\s+in\s*\(\s*select\b", "returns nothing if the subquery holds a NULL; use NOT EXISTS"),
    _h("queries", "", r"(?i)\b(?:delete\s+from\s+[\w.\"`]+|update\s+[\w.\"`]+\s+set\b)(?![^;]*\bwhere\b)[^;]*(?:;|[\"'`]\s*[),])", "changes every row, there is no WHERE"),
]

_LOOP = re.compile(r"^\s*(?:async\s+)?(?:for|while)\b|\.(?:forEach|map)\(\s*(?:async\b|\w+\s*=>|\()|^\s*(?:for|foreach)\s*\(")
_QUERY = re.compile(r"\.objects\.(?:get|filter|create)|\b(?:session|db|conn|cursor|connection|pool|client|em|entityManager)\.(?:query|execute|get|find\w*|fetch\w*|persist)\(|[rR]epository\.(?:find|save|get|delete|count)\w*\(|\bprisma\.\w+\.\w+\(|\.(?:findOne|findById|findByPk|findUnique|findFirst|updateOne|insertOne)\(")
_REMOTE = re.compile(r"\b(?:await\s+)?(?:fetch|axios(?:\.\w+)?|requests\.\w+|httpx\.\w+|restTemplate\.\w+)\(")


def hints(text: str, language: str, focus: str = "all", only_lines: set[int] | None = None) -> list[tuple[int, str, str]]:
    """(line, focus, message) for the lines that match a pattern."""
    lines, out = text.split("\n"), []
    for number, line in enumerate(lines, 1):
        if len(line) > 1000 or (only_lines is not None and number not in only_lines):
            continue
        for hint in HINTS:
            if (focus in ("all", hint.focus)) and (not hint.languages or language in hint.languages.split()) and hint.pattern.search(line):
                out.append((number, hint.focus, hint.message))
    if focus in ("all", "performance", "queries"):
        for number, kind, message in _in_loops(lines):
            if only_lines is None or number in only_lines:
                out.append((number, kind, message))
    return sorted(set(out))


def _in_loops(lines: list[str]) -> list[tuple[int, str, str]]:
    out: list[tuple[int, str, str]] = []
    loops: list[tuple[int, int]] = []  # (indentation, line)
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        while loops and indent <= loops[-1][0]:
            loops.pop()
        if loops and _QUERY.search(line):
            out.append((number, "queries", f"a query inside the loop of line {loops[-1][1]}: one query per item (N+1)"))
        elif loops and _REMOTE.search(line):
            out.append((number, "performance", f"a network call inside the loop of line {loops[-1][1]}: calls run one after another"))
        if _LOOP.search(line):
            loops.append((indent, number))
    return out


def parse_diff(diff: str) -> dict[str, set[int]]:
    """New line numbers of the added lines, per file."""
    out: dict[str, set[int]] = {}
    path, line = "", 0
    for text in diff.splitlines():
        if text.startswith("+++ "):
            name = text[4:].split("\t")[0]
            path = "" if name == "/dev/null" else name.removeprefix("b/")
            if path:
                out.setdefault(path, set())
        elif match := re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", text):
            line = int(match[1])
        elif path and text.startswith("+"):
            out[path].add(line)
            line += 1
        elif path and not text.startswith(("-", "\\")):
            line += 1
    return out


def number_diff(diff: str, limit: int = 24_000) -> str:
    """The diff with new line numbers in front, so findings can name real lines."""
    out, line, size = [], 0, 0
    for text in diff.splitlines():
        if text.startswith(("diff --git", "index ", "--- ", "similarity ", "new file mode", "deleted file mode")):
            continue
        if text.startswith("+++ "):
            shown = f"\nFile {text[4:].removeprefix('b/')}"
        elif match := re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)", text):
            line = int(match[1])
            shown = f"...{match[2]}"
        elif text.startswith("-"):
            shown = f"      {text}"
        else:
            shown = f"{line:>5} {text}"
            line += 1
        size += len(shown) + 1
        if size > limit:
            out.append("[... the rest of the diff is left out; review the remaining files one by one ...]")
            break
        out.append(shown[:400])
    return "\n".join(out).strip()


def is_test(path: str) -> bool:
    return bool(re.search(r"(?:^|/)(?:tests?|__tests__|spec|androidTest)/|(?:^|/)test_[^/]+$|[._-](?:test|spec|tests)\.\w+$|Tests?\.(?:java|kt|cs)$", path))
