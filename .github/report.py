"""Turns a JUnit report into annotations, so results are visible without downloading logs."""

import sys
import xml.etree.ElementTree as ET


def note(kind: str, title: str, text: str) -> None:
    text = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::{kind} title={title}::{text[:3800]}")


name, path = sys.argv[1], sys.argv[2]
try:
    root = ET.parse(path).getroot()  # noqa: S314 - our own report
except (OSError, ET.ParseError) as exc:
    note("error", name, f"no test report: {exc}")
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
