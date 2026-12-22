"""Reads the exact versions a project uses from its lock files."""

from __future__ import annotations

import json
import re
import tomllib
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from ..coding.index import list_files


@dataclass(frozen=True, slots=True)
class Package:
    ecosystem: str  # as osv.dev calls it
    name: str
    version: str
    file: str
    line: int = 0


def _line(text: str, needle: str, start: int = 0) -> int:
    at = text.find(needle, start)
    return text.count("\n", 0, at) + 1 if at >= 0 else 0


def _npm(text: str, file: str) -> Iterator[Package]:
    data = json.loads(text)
    for path, info in (data.get("packages") or {}).items():
        if path and info.get("version") and not info.get("link"):
            name = info.get("name") or path.rsplit("node_modules/", 1)[-1]
            yield Package("npm", name, info["version"], file, _line(text, f'"{path}"'))
    if "packages" not in data:

        def walk(deps: dict) -> Iterator[Package]:
            for name, info in deps.items():
                if re.match(r"\d", str(info.get("version", ""))):
                    yield Package("npm", name, info["version"], file, _line(text, f'"{name}": {{'))
                yield from walk(info.get("dependencies") or {})

        yield from walk(data.get("dependencies") or {})


def _yarn(text: str, file: str) -> Iterator[Package]:
    for match in re.finditer(r'^"?((?:@[^@/\s"]+/)?[^@\s",]+)@[^\n]*:\n(?:[ \t]+[^\n]*\n)*?[ \t]+version:?\s+"?([^"\s]+)', text, re.M):
        if "workspace:" not in match[0].split("\n", 1)[0]:
            yield Package("npm", match[1], match[2], file, text.count("\n", 0, match.start()) + 1)


def _pnpm(text: str, file: str) -> Iterator[Package]:
    part = text[text.find("\npackages:") :]
    for match in re.finditer(r"^  '?/?((?:@[\w.-]+/)?[\w.-]+)[@/](\d[^:('\s]*)[^:\n]*:\s*$", part, re.M):
        yield Package("npm", match[1], match[2], file, _line(text, match[0].strip()))


def _requirements(text: str, file: str) -> Iterator[Package]:
    for number, line in enumerate(text.split("\n"), 1):
        if match := re.match(r"\s*([A-Za-z0-9][\w.-]*)(?:\[[^\]]*\])?\s*===?\s*([\w.!+-]+)", line):
            yield Package("PyPI", match[1], match[2], file, number)


def _toml_packages(ecosystem: str) -> Callable[[str, str], Iterator[Package]]:
    def read(text: str, file: str) -> Iterator[Package]:
        at = 0
        for info in tomllib.loads(text).get("package", []):
            source = info.get("source")
            at = max(at, text.find(f'name = "{info.get("name")}"', at))
            if info.get("version") and not (isinstance(source, dict) and {"editable", "virtual", "directory", "path"} & set(source)) and not (ecosystem == "crates.io" and source is None):
                yield Package(ecosystem, info["name"], info["version"], file, text.count("\n", 0, at) + 1)

    return read


def _pipfile(text: str, file: str) -> Iterator[Package]:
    data = json.loads(text)
    for part in ("default", "develop"):
        for name, info in (data.get(part) or {}).items():
            if str(info.get("version", "")).startswith("=="):
                yield Package("PyPI", name, info["version"][2:], file, _line(text, f'"{name}"'))


def _pom(text: str, file: str) -> Iterator[Package]:
    try:
        root = ET.fromstring(re.sub(r"<!DOCTYPE[^>]*>", "", text))  # noqa: S314 - no entities without a doctype
    except ET.ParseError:
        return
    ns = {"m": root.tag[1:].split("}")[0]} if root.tag.startswith("{") else {}
    find = (lambda e, tag: e.findtext(f"m:{tag}", "", ns)) if ns else (lambda e, tag: e.findtext(tag, ""))
    prefix = "m:" if ns else ""
    props = {child.tag.split("}")[-1]: (child.text or "").strip() for block in root.findall(f"{prefix}properties", ns) for child in block}
    parent = root.find(f"{prefix}parent", ns)
    if parent is not None:
        props.setdefault("project.parent.version", find(parent, "version"))
    props.setdefault("project.version", find(root, "version") or props.get("project.parent.version", ""))
    nodes = [*root.iter(f"{{{ns['m']}}}dependency" if ns else "dependency"), *([parent] if parent is not None else [])]
    for node in nodes:
        group, artifact, version = find(node, "groupId").strip(), find(node, "artifactId").strip(), find(node, "version").strip()
        for _ in range(3):
            version = re.sub(r"\$\{([^}]+)\}", lambda m: props.get(m[1], m[0]), version)
        if group and artifact and re.match(r"\d", version):
            yield Package("Maven", f"{group}:{artifact}", version, file, _line(text, f"<artifactId>{artifact}</artifactId>"))


def _gradle(text: str, file: str) -> Iterator[Package]:
    if file.endswith(".lockfile"):
        pattern = r"^([\w.-]+):([\w.-]+):([\w.+-]+)="
    else:
        pattern = r"""(?:implementation|api|compileOnly|runtimeOnly|testImplementation|classpath|annotationProcessor)\s*\(?\s*["']([\w.-]+):([\w.-]+):(\d[\w.+-]*)["']"""
    for match in re.finditer(pattern, text, re.M):
        yield Package("Maven", f"{match[1]}:{match[2]}", match[3], file, text.count("\n", 0, match.start()) + 1)


def _go(text: str, file: str) -> Iterator[Package]:
    for number, line in enumerate(text.split("\n"), 1):
        if match := re.match(r"\s*(?:require\s+)?([\w.-]+\.[\w.-]+/\S+|gopkg\.in/\S+)\s+v(\d\S*)", line):
            yield Package("Go", match[1], match[2], file, number)
    if match := re.search(r"^go (\d+\.\d+\.\d+)", text, re.M):
        yield Package("Go", "stdlib", match[1], file, text.count("\n", 0, match.start()) + 1)


def _composer(text: str, file: str) -> Iterator[Package]:
    data = json.loads(text)
    for info in [*(data.get("packages") or []), *(data.get("packages-dev") or [])]:
        yield Package("Packagist", info["name"], str(info["version"]).removeprefix("v"), file, _line(text, f'"name": "{info["name"]}"'))


def _gemfile(text: str, file: str) -> Iterator[Package]:
    for number, line in enumerate(text.split("\n"), 1):
        if match := re.match(r"    ([\w.-]+) \((\d[\w.]*)[^)]*\)$", line):
            yield Package("RubyGems", match[1], match[2], file, number)


def _pubspec(text: str, file: str) -> Iterator[Package]:
    for match in re.finditer(r"^  (\w+):\n((?:    [^\n]*\n)+)", text, re.M):
        version = re.search(r'version:\s*"?([\w.+-]+)', match[2])
        if version and "source: hosted" in match[2]:
            yield Package("Pub", match[1], version[1], file, text.count("\n", 0, match.start()) + 1)


def _nuget(text: str, file: str) -> Iterator[Package]:
    for packages in (json.loads(text).get("dependencies") or {}).values():
        for name, info in packages.items():
            if info.get("resolved"):
                yield Package("NuGet", name, info["resolved"], file, _line(text, f'"{name}"'))


_READERS: list[tuple[re.Pattern[str], Callable[[str, str], Iterator[Package]]]] = [
    (re.compile(p, re.I), reader)
    for p, reader in (
        (r"(?:package-lock|npm-shrinkwrap)\.json$", _npm), (r"yarn\.lock$", _yarn), (r"pnpm-lock\.yaml$", _pnpm), (r"requirements[\w.-]*\.txt$", _requirements),
        (r"(?:poetry|uv|pdm)\.lock$", _toml_packages("PyPI")), (r"Pipfile\.lock$", _pipfile), (r"pom\.xml$", _pom), (r"(?:gradle\.lockfile|build\.gradle(?:\.kts)?)$", _gradle), (r"go\.mod$", _go),
        (r"Cargo\.lock$", _toml_packages("crates.io")), (r"composer\.lock$", _composer), (r"Gemfile\.lock$", _gemfile), (r"pubspec\.lock$", _pubspec), (r"packages\.lock\.json$", _nuget),
    )
]  # fmt: skip


def packages_of(root: Path) -> tuple[list[Package], list[str]]:
    """(packages, files that were read). A file that cannot be parsed is left out of the second list."""
    found: dict[tuple[str, str, str], Package] = {}
    read: list[str] = []
    for file in list_files(root):
        name = file.rsplit("/", 1)[-1]
        reader = next((r for pattern, r in _READERS if pattern.match(name)), None)
        path = root / file
        if reader is None or not path.is_file() or path.stat().st_size > 30_000_000:
            continue
        try:
            for package in reader(path.read_text(encoding="utf-8", errors="replace"), file):
                found.setdefault((package.ecosystem, package.name.lower(), package.version), package)
            read.append(file)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return list(found.values()), read


# -- severity ---------------------------------------------------------------------------------------

_CVSS3 = {
    "AV": {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2}, "AC": {"L": 0.77, "H": 0.44}, "UI": {"N": 0.85, "R": 0.62},
    "C": {"H": 0.56, "L": 0.22, "N": 0.0}, "I": {"H": 0.56, "L": 0.22, "N": 0.0}, "A": {"H": 0.56, "L": 0.22, "N": 0.0},
}  # fmt: skip


def cvss3(vector: str) -> float | None:
    """Base score of a CVSS 3 vector, by the published formula."""
    parts = dict(p.split(":", 1) for p in vector.split("/") if ":" in p)
    try:
        changed = parts["S"] == "C"
        rights = {"N": 0.85, "L": 0.68 if changed else 0.62, "H": 0.5 if changed else 0.27}[parts["PR"]]
        value = {k: table[parts[k]] for k, table in _CVSS3.items()}
    except KeyError:
        return None
    base = 1 - (1 - value["C"]) * (1 - value["I"]) * (1 - value["A"])
    impact = 7.52 * (base - 0.029) - 3.25 * (base - 0.02) ** 15 if changed else 6.42 * base
    if impact <= 0:
        return 0.0
    exploit = 8.22 * value["AV"] * value["AC"] * rights * value["UI"]
    score = min(10.0, 1.08 * (impact + exploit) if changed else impact + exploit)
    tenths = round(score * 100_000)
    return tenths / 100_000 if tenths % 10_000 == 0 else (tenths // 10_000 + 1) / 10


def severity_of(vuln: dict) -> tuple[str, str]:
    """(severity, where it comes from) of an OSV record."""
    named = str((vuln.get("database_specific") or {}).get("severity", "")).lower()
    if named in ("critical", "high", "moderate", "medium", "low"):
        return ("medium" if named == "moderate" else named), "advisory"
    for item in vuln.get("severity") or []:
        if item.get("type") == "CVSS_V3" and (score := cvss3(item.get("score", ""))) is not None:
            return rating(score), f"CVSS {score}"
    return "medium", "not rated"


def rating(score: float) -> str:
    return "critical" if score >= 9 else "high" if score >= 7 else "medium" if score >= 4 else "low" if score > 0 else "info"


def fixed_versions(vuln: dict, package: Package) -> list[str]:
    out = []
    for affected in vuln.get("affected") or []:
        name = (affected.get("package") or {}).get("name", "")
        if name.lower().replace("_", "-") != package.name.lower().replace("_", "-"):
            continue
        for span in affected.get("ranges") or []:
            if span.get("type") != "GIT":
                out += [e["fixed"] for e in span.get("events") or [] if "fixed" in e]
    return sorted(dict.fromkeys(out), key=_key)


def _key(version: str) -> tuple:
    return tuple((0, int(p)) if p.isdigit() else (-1, 0) for p in re.split(r"[.+-]", version))


def next_fix(version: str, fixed: list[str]) -> str:
    """The first fixed version above the installed one, the one that needs the smallest step."""
    return next((f for f in fixed if _key(f) > _key(version)), "")
