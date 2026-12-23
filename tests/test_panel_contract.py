"""Every control of the panel against the server: does the tool or address exist, and does it accept what is sent?

This reads the source of the panel, so it also covers controls that no browser test presses.
"""

import asyncio
import re
import typing
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from jarvis.api import routes as server
from jarvis.api.auth import Sessions
from jarvis.runtime import Jarvis

SOURCE = Path(__file__).parents[1] / "ui" / "src"
CLOSING = {"{": "}", "(": ")", "[": "]"}


def closing(text, start):
    """The position after the bracket or quote that ends what begins at `start`. Strings and templates are skipped."""
    if text[start] in "'\"":
        i = start + 1
        while text[i] != text[start]:
            i += 2 if text[i] == "\\" else 1
        return i + 1
    stack, i = [], start
    while i < len(text):
        c = text[i]
        if stack and stack[-1] == "`":
            if c == "\\":
                i += 1
            elif c == "`":
                stack.pop()
                if not stack:
                    return i + 1
            elif text.startswith("${", i):
                stack.append("}")
                i += 1
        elif c in "'\"":
            i = closing(text, i)
            continue
        elif c == "`":
            stack.append("`")
        elif c in CLOSING:
            stack.append(CLOSING[c])
        elif stack and c == stack[-1]:
            stack.pop()
            if not stack:
                return i + 1
        i += 1
    raise AssertionError(f"unbalanced: {text[start:start + 80]}")


def split(text):
    """'a, b: f(x, y)' -> ['a', 'b: f(x, y)']"""
    parts, i, last = [], 0, 0
    while i < len(text):
        if text[i] in "({[`'\"":
            i = closing(text, i)
            continue
        if text[i] == ",":
            parts.append(text[last:i])
            last = i + 1
        i += 1
    parts.append(text[last:])
    return [p.strip() for p in parts if p.strip()]


def fields(literal):
    """{ a: 1, b, ...c } -> {'a': '1', 'b': None}, True when something is spread into it"""
    found, spread = {}, False
    for part in split(literal.strip()[1:-1]):
        if part.startswith("..."):
            spread = True
            continue
        name, colon, value = part.partition(":")
        found[name.strip().strip("'\"")] = value.strip() if colon else None
    return found, spread


def value_of(source):
    """The value of a literal, or None for an expression."""
    if source is None:
        return None
    if match := re.fullmatch(r"'([^']*)'", source):
        return match[1]
    if re.fullmatch(r"-?\d+(?:\.\d+)?", source):
        return float(source) if "." in source else int(source)
    return {"true": True, "false": False}.get(source)


def calls(names):
    """(file:line, name, arguments) of every call of one of these functions."""
    pattern = re.compile(rf"(?<![\w.])({'|'.join(names)})(?:<(?:[^<>()]|<[^<>]*>)*>)?\(")
    for file in sorted(SOURCE.rglob("*.ts*")):
        text = file.read_text(encoding="utf-8")
        for match in pattern.finditer(text):
            if text[: match.start()].endswith("function "):
                continue
            end = closing(text, match.end() - 1)
            yield f"{file.name}:{text.count(chr(10), 0, match.start()) + 1}", match[1], split(text[match.end() : end - 1])


@pytest.fixture(scope="module")
def jarvis(tmp_path_factory):
    app = Jarvis(tmp_path_factory.mktemp("home"), detect_hardware=False)
    yield app
    app.db.close()


def test_every_tool_gets_what_it_expects(jarvis):
    problems, seen = [], set()
    for where, name, args in calls(("tool", "must", "press")):
        if not re.fullmatch(r"'[a-z_]+'", args[0]):  # only the helpers themselves pass a name on, so every other one stands here
            assert args[0] == "id" and (where.split(":")[0], name) in {("api.ts", "tool"), ("desktop.tsx", "must")}, f"{where}: a tool that is chosen by an expression cannot be checked: {args[0]}"
            continue
        tool = jarvis.tools.get(args[0].strip("'"))
        if tool is None:
            problems.append(f"{where}: there is no tool {args[0]}")
            continue
        seen.add(tool.id)
        given, spread = fields(args[1]) if len(args) > 1 and args[1].startswith("{") else ({}, len(args) > 1)
        known = tool.params.model_fields
        problems += [f"{where}: {tool.id} has no '{name}'" for name in given if name not in known]
        problems += [f"{where}: {tool.id} needs '{name}'" for name, field in known.items() if field.is_required() and name not in given and not spread]
        for name, source in given.items():
            literals = [value_of(source)] if source is None or "?" not in source else [value_of(s) for s in re.findall(r"[?:]\s*('[^']*')", source)]
            for value in literals:
                if value is not None and name in known:
                    try:
                        TypeAdapter(known[name].annotation).validate_python(value)
                    except ValidationError as exc:
                        problems.append(f"{where}: {tool.id}.{name} = {value!r}: {exc.errors()[0]['msg']}")
    assert not problems, "\n".join(problems)
    assert len(seen) >= 30, len(seen)


def test_no_control_hides_that_its_action_failed():
    """`must` turns a failure into a message. Whoever uses `tool` itself has to look at the result."""
    careless = []
    for file in sorted(SOURCE.rglob("*.ts*")):
        for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"(?<![\w.])tool\('", line) and not re.search(r"\.ok\b|show\('", line):
                careless.append(f"{file.name}:{number}")
    assert not careless


def test_every_address_exists(jarvis):
    routes = [(route.path_regex, route.methods, route) for route in server.build(jarvis, Sessions(jarvis), asyncio.Event()).routes]
    problems, seen, bodies = [], set(), 0
    for where, name, args in calls(("api", "download", "picture", "useData")):
        paths = re.findall(r"['`](/[^'`]*)['`]", args[0])  # a condition may choose between several
        if not paths:  # the helpers themselves, and a page that builds its address before
            variable = re.fullmatch(r"(path|query)|`\$\{(query)\}&.*`", args[0], re.S)
            assert variable, f"{where}: {args[0]}"
            built = re.search(rf"const {variable[1] or variable[2]} = (.*)", (SOURCE / next(SOURCE.rglob(where.split(":")[0]))).read_text(encoding="utf-8"))
            paths = re.findall(r"['`](/[^'`]*)['`]", built[1]) if built else []
        method, body = "GET", None
        if name == "api" and len(args) > 1:
            options, _ = fields(args[1])
            method, body = value_of(options.get("method")) or ("POST" if "body" in options else "GET"), options.get("body")
        for path in paths:
            plain = re.sub(r"\$\{[^}]*\}", "x", path).split("?")[0]
            hit = next((route for regex, methods, route in routes if methods and method in methods and regex.match(plain)), None)
            if hit is None:
                problems.append(f"{where}: {method} {plain}")
                continue
            seen.add(f"{method} {hit.path}")
            model = typing.get_type_hints(hit.endpoint, vars(server)).get("body")
            if body and body.startswith("{") and isinstance(model, type) and issubclass(model, server.Body):
                given, spread = fields(body)
                bodies += 1
                problems += [f"{where}: {hit.path} has no field '{n}'" for n in given if n not in model.model_fields]
                problems += [f"{where}: {hit.path} needs '{n}'" for n, field in model.model_fields.items() if field.is_required() and n not in given and not spread]
    assert not problems, "\n".join(problems)
    assert len(seen) > 70 and bodies > 20


def test_advice_never_names_a_package_that_does_not_exist():
    """JARVIS is not on the public package index. Whoever took its name there would run their code on the owner's computer."""
    root = SOURCE.parents[1]
    files = [*(root / "jarvis").rglob("*.py"), *(root / "jarvis" / "data").glob("*.json"), *SOURCE.rglob("*.ts*"), *root.glob("*.md"), *(root / "docs").glob("*.md")]
    assert len(files) > 100
    assert not [str(f) for f in files if re.search(r"pip3? install [^\n]{0,20}jarvis-", f.read_text(encoding="utf-8")) and f.name != "extras.py"]
