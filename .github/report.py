"""Turns a JUnit report, or the log of a script, into annotations, so results are visible without downloading logs."""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def note(kind: str, title: str, text: str) -> None:
    text = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::{kind} title={title}::{text[:3800]}")


def tail(path: str, size: int = 3500) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace").replace("\0", "")[-size:]


name, path = sys.argv[1], sys.argv[2]
if path.endswith(".log"):
    note("notice", name, tail(path))
    raise SystemExit
try:
    root = ET.parse(path).getroot()  # noqa: S314 - our own report
except (OSError, ET.ParseError) as exc:
    note("error", name, f"no test report: {exc}")
    # The tests were ended from outside. The log names the last one and where it was.
    for log in sys.argv[3:]:
        note("error", f"{name} log", tail(log))
    raise SystemExit(1) from exc
cases = list(root.iter("testcase"))
bad, skipped = [], []
for case in cases:
    label = f"{case.get('classname', '').split('.')[-1]}::{case.get('name')}"
    problem = case.find("failure") if case.find("failure") is not None else case.find("error")
    if problem is not None:
        bad.append((label, (problem.text or problem.get("message") or "")[-1500:]))
    elif case.find("skipped") is not None:
        skipped.append(f"{label}: {case.find('skipped').get('message')}")
slow = sorted(cases, key=lambda c: -float(c.get("time", 0)))[:6]
summary = f"{len(cases) - len(bad) - len(skipped)} passed, {len(bad)} failed, {len(skipped)} skipped\nslowest: " + ", ".join(f"{c.get('name')} {float(c.get('time', 0)):.1f}s" for c in slow)
details = [f"{case.get('name')}: {p.get('value')}" for case in cases for p in case.iter("property")]
note("notice", name, summary + "\n" + "\n".join(sorted(set(skipped))[:12]))
if details:
    note("notice", f"{name} details", "\n".join(details))
# GitHub shows at most ten annotations of a kind per step, so failures are packed together.
pack = ""
for label, text in bad:
    entry = f"--- {label}\n{text}\n"
    if len(pack) + len(entry) > 3500:
        note("error", name, pack)
        pack = ""
    pack += entry
if pack:
    note("error", name, pack)
