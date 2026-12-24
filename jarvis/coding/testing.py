"""Runs a project's own tests and reads the result. Only a test that ran counts as passed."""

from __future__ import annotations

import re
import shutil
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class Counts:
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    failures: list[str] = field(default_factory=list)


def _sum(pattern: str, text: str) -> int:
    return sum(int(n) for n in re.findall(pattern, text))


def _last(pattern: str, text: str) -> int:
    found = re.findall(pattern, text)
    return int(found[-1]) if found else 0


def _pytest(text: str, _folder: Path) -> Counts | None:
    lines = [line for line in text.splitlines() if re.search(r"\b\d+ (?:passed|failed|errors?|skipped|deselected|xfailed)\b.* in [\d.]+s|^no tests ran", line)]
    if not lines:
        return None
    end = lines[-1]
    return Counts(_last(r"(\d+) passed", end), _last(r"(\d+) failed", end) + _last(r"(\d+) errors?", end), _last(r"(\d+) skipped", end) + _last(r"(\d+) xfailed", end), re.findall(r"^(?:FAILED|ERROR) (.+)$", text, re.M))


def _unittest(text: str, _folder: Path) -> Counts | None:
    ran = re.findall(r"^Ran (\d+) tests? in", text, re.M)
    if not ran:
        return None
    bad = _last(r"failures=(\d+)", text) + _last(r"errors=(\d+)", text)
    skipped = _last(r"skipped=(\d+)", text)
    return Counts(int(ran[-1]) - bad - skipped, bad, skipped, re.findall(r"^(?:FAIL|ERROR): (.+)$", text, re.M))


def _node(text: str, _folder: Path) -> Counts | None:
    failures = [f.strip() for f in re.findall(r"^\s*(?:●|✕|×|✖|FAIL)\s+(.+)$", text, re.M)]
    if line := re.findall(r"^\s*Tests:?\s+(.*\d+ (?:passed|failed|skipped|todo).*)$", text, re.M):  # Jest, Vitest
        end = " ".join(line)
        return Counts(_sum(r"(\d+) passed", end), _sum(r"(\d+) failed", end), _sum(r"(\d+) (?:skipped|todo)", end), failures)
    if re.search(r"^\s*\d+ passing", text, re.M):  # Mocha, Cypress
        return Counts(_sum(r"(?m)^\s*(\d+) passing", text), _sum(r"(?m)^\s*(\d+) failing", text), _sum(r"(?m)^\s*(\d+) pending", text), re.findall(r"^\s+\d+\) (.+)$", text, re.M))
    if re.search(r"^(?:#|ℹ) pass \d+", text, re.M):  # node --test
        return Counts(_sum(r"(?m)^(?:#|ℹ) pass (\d+)", text), _sum(r"(?m)^(?:#|ℹ) fail (\d+)", text), _sum(r"(?m)^(?:#|ℹ) skipped (\d+)", text), re.findall(r"^\s*(?:not ok \d+ - |✖ )(.+)$", text, re.M))
    if done := re.findall(r"(?:Executed|TOTAL:?) (\d+) of \d+.*?(SUCCESS|\((\d+) FAILED\))", text):  # Karma
        bad = int(done[-1][2] or 0)
        return Counts(int(done[-1][0]) - bad, bad)
    return None


def _reports(folder: Path, pattern: str) -> Counts | None:
    """JUnit XML, which Maven and Gradle write whatever they print."""
    out, found = Counts(), False
    for file in sorted(folder.glob(pattern))[:2000]:
        try:
            root = ET.parse(file).getroot()  # noqa: S314 - written by the build that just ran
        except (OSError, ET.ParseError):
            continue
        for suite in [root] if root.tag == "testsuite" else root.iter("testsuite"):
            found = True
            total, bad = int(suite.get("tests", 0)), int(suite.get("failures", 0)) + int(suite.get("errors", 0))
            skipped = int(suite.get("skipped", 0) or 0)
            out.passed, out.failed, out.skipped = out.passed + total - bad - skipped, out.failed + bad, out.skipped + skipped
            for case in suite.iter("testcase"):
                if case.find("failure") is not None or case.find("error") is not None:
                    out.failures.append(f"{case.get('classname')}.{case.get('name')}")
    return out if found else None


def _maven(text: str, folder: Path) -> Counts | None:
    # One closing line per module; lines with a time belong to single classes.
    totals = [m for m in re.findall(r"^(?:\[\w+\]\s*)?Tests run: (\d+), Failures: (\d+), Errors: (\d+), Skipped: (\d+)\s*$", text, re.M)]
    if not totals:
        return _reports(folder, "**/target/surefire-reports/TEST-*.xml") if "BUILD SUCCESS" in text and "T E S T S" in text else None
    run, failed, errors, skipped = (sum(int(t[i]) for t in totals) for i in range(4))
    return Counts(run - failed - errors - skipped, failed + errors, skipped, re.findall(r"^\[ERROR\]\s+((?:[\w.]+)\.\w+:\d+.*)$", text, re.M))


def _gradle(text: str, folder: Path) -> Counts | None:
    return _reports(folder, "**/build/test-results/test*/*.xml")


def _go(text: str, _folder: Path) -> Counts | None:
    out = Counts(len(re.findall(r"^\s*--- PASS", text, re.M)), len(re.findall(r"^\s*--- FAIL", text, re.M)), len(re.findall(r"^\s*--- SKIP", text, re.M)), re.findall(r"^\s*--- FAIL: (\S+)", text, re.M))
    broken = re.findall(r"^FAIL\s+(\S+) \[(?:build|setup) failed\]", text, re.M)
    out.failed += len(broken)
    out.failures += [f"{name} does not build" for name in broken]
    return out if out.passed + out.failed + out.skipped else None


def _cargo(text: str, _folder: Path) -> Counts | None:
    if "test result:" not in text:
        return None
    return Counts(_sum(r"test result:.*? (\d+) passed", text), _sum(r"test result:.*? (\d+) failed", text), _sum(r"test result:.*? (\d+) ignored", text), re.findall(r"^test (\S+) \.\.\. FAILED", text, re.M))


def _dart(text: str, _folder: Path) -> Counts | None:
    states = re.findall(r"^\d+:\d+ \+(\d+)(?: ~(\d+))?(?: -(\d+))?:", text.replace("\r", "\n"), re.M)
    if not states:
        return None
    passed, skipped, failed = states[-1]
    return Counts(int(passed), int(failed or 0), int(skipped or 0), re.findall(r"^\d+:\d+ .*?: (.+) \[E\]", text, re.M))


def _dotnet(text: str, _folder: Path) -> Counts | None:
    if not re.search(r"Passed:\s+\d+", text):
        return None
    return Counts(_sum(r"Passed:\s+(\d+)", text), _sum(r"Failed:\s+(\d+)", text), _sum(r"Skipped:\s+(\d+)", text), re.findall(r"^\s+Failed (\S+) \[", text, re.M))


def _ctest(text: str, _folder: Path) -> Counts | None:
    if not (m := re.search(r"tests passed(?:, (\d+) tests? failed)? out of (\d+)", text)):
        return Counts() if "No tests were found" in text else None
    failed = int(m[1] or 0)
    return Counts(int(m[2]) - failed, failed, 0, re.findall(r"^\s+\d+ - (\S+) \(", text, re.M))


def _phpunit(text: str, _folder: Path) -> Counts | None:
    if m := re.search(r"OK \((\d+) tests?", text):
        return Counts(int(m[1]))
    if m := re.search(r"Tests: (\d+)", text):
        bad = _last(r"Failures: (\d+)", text) + _last(r"Errors: (\d+)", text)
        return Counts(int(m[1]) - bad, bad, 0, re.findall(r"^\d+\) (\S+::.+)$", text, re.M))
    return None


PARSERS: dict[str, Callable[[str, Path], Counts | None]] = {
    "pytest": _pytest, "unittest": _unittest, "node": _node, "maven": _maven, "gradle": _gradle, "go": _go, "cargo": _cargo, "dart": _dart, "dotnet": _dotnet, "ctest": _ctest, "phpunit": _phpunit,
}  # fmt: skip


def judge(parser: str, exit_code: int | None, timed_out: bool, output: str, folder: Path) -> tuple[str, Counts]:
    """(status, counts). 'passed' needs a clean exit and at least one test that really ran."""
    counts = PARSERS[parser](output, folder) if parser in PARSERS else None
    if timed_out:
        return "timeout", counts or Counts()
    if counts is None:
        if parser == "exit":
            return ("passed" if exit_code == 0 else "failed"), Counts()
        return ("unclear" if exit_code == 0 else "error"), Counts()
    if counts.failed or exit_code not in (0, 5):
        return ("failed" if counts.failed else "error"), counts
    return ("passed" if counts.passed else "no_tests"), counts


def describe(status: str, counts: Counts) -> str:
    numbers = f"{counts.passed} passed, {counts.failed} failed" + (f", {counts.skipped} skipped" if counts.skipped else "")
    return {
        "passed": f"Tests passed: {numbers}" if counts.passed else "The test command finished without errors",
        "failed": f"Tests failed: {numbers}" if counts.failed else "The test command reported a failure",
        "error": "The tests could not run to the end" + (f" ({numbers})" if counts.passed or counts.failed else ""),
        "timeout": "The tests were stopped because they took too long",
        "no_tests": "No tests ran",
        "unclear": "The test command finished, but its output shows no test results",
    }[status]


_INTERESTING = re.compile(r"error|exception|fail|assert|expected|traceback|panic|cannot|undefined|not found|^E |^\s*at ", re.I)


def essence(output: str, limit: int = 7000) -> str:
    """The part of a long test log that explains failures."""
    if len(output) <= limit:
        return output
    lines = output.splitlines()
    keep: set[int] = set(range(max(0, len(lines) - 30), len(lines)))
    size = sum(len(lines[i]) for i in keep)
    for i, line in enumerate(lines):
        if _INTERESTING.search(line):
            for j in range(max(0, i - 1), min(len(lines), i + 3)):
                if j not in keep and size < limit:
                    keep.add(j)
                    size += len(lines[j]) + 1
    out, previous = [], -1
    for i in sorted(keep):
        if i != previous + 1:
            out.append("[...]")
        out.append(lines[i][:400])
        previous = i
    return "\n".join(out)


def runnable(argv: list[str]) -> list[str] | None:
    """The command with the program's full path, or None when it is not installed."""
    exe = argv[0] if Path(argv[0]).is_file() else shutil.which(argv[0])
    return [str(exe), *argv[1:]] if exe else None
