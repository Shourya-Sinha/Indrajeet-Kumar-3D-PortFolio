"""Signs of trouble on this computer: what Windows logged, what starts by itself, and what JARVIS itself refused.

Only reading. What a log could not tell, because it needs administrator rights or is switched off, is listed as such.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import time
from typing import TYPE_CHECKING, Any

from ..config.paths import data_file
from ..core.process import clean_env
from .rules import Finding

if TYPE_CHECKING:
    from ..runtime import Jarvis

_HOST = r"(?:powershell|pwsh|cmd|wscript|cscript|mshta|rundll32|regsvr32|msiexec|bitsadmin|certutil)(?:\.exe)?"
_ODD = [
    (re.compile(p, re.I), why)
    for p, why in (
        (r"-e(?:nc(?:odedcommand)?|c)?\s+[A-Za-z0-9+/=]{40,}", "runs a hidden (encoded) PowerShell command"),
        (rf"{_HOST}.*\bhttps?://", "loads something from the internet and runs it"),
        (r"-w(?:indowstyle)?\s+hidden", "starts PowerShell in a hidden window"),
        (r"\\(?:temp|tmp|\$recycle\.bin|downloads|users\\public)\\[^\"]*\.(?:exe|dll|ps1|vbs|js|bat|cmd|scr|hta)\b", "starts a program from a temporary or download folder"),
        (r"\\appdata\\roaming\\[^\\\"]+\.(?:exe|ps1|vbs|js|bat|scr|hta)\b", "starts a program that lies directly in the AppData folder"),
        (r"\b(?:mshta|regsvr32)(?:\.exe)?\s+[^\n]*(?:javascript:|vbscript:|/i:http|scrobj)", "uses a Windows tool to run a hidden script"),
        (r"\.(?:pdf|docx?|xlsx?|jpg|png|txt)\.(?:exe|scr|js|vbs|bat)\b", "hides its type behind a second file ending"),
    )
]


def odd(command: str) -> str:
    """Why a command that starts by itself deserves a look, or an empty string."""
    return next((why for pattern, why in _ODD if pattern.search(command)), "")


async def collect(app: Jarvis, hours: float) -> dict[str, Any]:
    """Runs the reading script. Raises ValueError when PowerShell gives no usable answer."""
    if sys.platform != "win32":
        return {"unavailable": {"windows": "Windows event logs exist only on Windows."}}
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if shell is None:
        return {"unavailable": {"windows": "PowerShell was not found."}}
    # The script arrives as text, so no execution policy has to be changed or bypassed.
    argv = [shell, "-NoProfile", "-NonInteractive", "-Command", "& ([scriptblock]::Create([Console]::In.ReadToEnd()))"]
    result = await app.processes.run(argv, timeout=120, env=clean_env(extra={"JARVIS_HOURS": f"{hours:g}"}), stdin=data_file("events.ps1").read_bytes(), limit=4_000_000)
    start = result.output.find("{")
    if start < 0:
        raise ValueError(f"PowerShell gave no answer: {result.output.strip()[:300]}")
    return json.loads(result.output[start:])


def _many(value: Any) -> list[dict[str, Any]]:
    """PowerShell writes a list with one entry as the entry itself."""
    return value if isinstance(value, list) else [value] if isinstance(value, dict) and value else []


def judge(data: dict[str, Any]) -> list[Finding]:
    """Turns the facts into findings, by fixed rules."""
    out: list[Finding] = []

    def add(rule: str, title: str, severity: str, evidence: str, fix: str, confidence: str = "high") -> None:
        out.append(Finding(rule, title, severity, confidence, "host", "this computer", 0, evidence[:600], fix, "", "events"))

    if av := data.get("antivirus"):
        passive = "passive" in str(av.get("mode", "")).lower()
        if not av.get("realtime") and not passive:
            add("antivirus-off", "Virus protection does not watch your files", "high", f"Real-time protection: {av.get('realtime')}, mode: {av.get('mode') or 'unknown'}", "Turn it on in Windows Security > Virus & threat protection. If you did not switch it off yourself, treat this as an attack and run an offline scan.")
        elif av.get("signature_days", 0) > 7 and not passive:
            add("antivirus-old", f"The virus definitions are {av['signature_days']} days old", "medium", f"Age: {av['signature_days']} days", "Open Windows Security > Virus & threat protection updates and check for updates.")
    for d in _many(data.get("detections")):
        done = "remov" in str(d.get("action", "")).lower() or "quarantin" in str(d.get("action", "")).lower() or "block" in str(d.get("action", "")).lower()
        add(f"malware-{d.get('threat') or 'unnamed'}", f"Defender found {d.get('threat') or 'a threat'}", "low" if done else "critical", f"{d.get('time')} {d.get('path')}; action: {d.get('action') or 'none'}", "It was handled. Think about where the file came from." if done else "Open Windows Security > Protection history and remove it. Do not open the file.")
    for p in _many(data.get("firewall")):
        if not p.get("enabled"):
            add(f"firewall-{p['name'].lower()}", f"The firewall is off for {p['name'].lower()} networks", "high" if p["name"].lower() == "public" else "medium", f"Profile {p['name']}: off", "Turn it on in Windows Security > Firewall & network protection.")
    failed = _many(data.get("failed_logons"))
    if len(failed) >= 10:
        users: dict[str, int] = {}
        for f in failed:
            users[f"{f.get('user') or '?'} from {f.get('from') or 'this computer'}"] = users.get(f"{f.get('user') or '?'} from {f.get('from') or 'this computer'}", 0) + 1
        top = ", ".join(f"{k} ({n})" for k, n in sorted(users.items(), key=lambda kv: -kv[1])[:5])
        remote = any(str(f.get("from") or "-") not in ("-", "127.0.0.1", "::1", "") for f in failed)
        add("failed-logons", f"{len(failed)} failed sign-ins", "high" if remote and len(failed) >= 30 else "medium", top, "If these are not your own typing errors, switch off remote desktop, choose a longer password and check which device tries.", "medium")
    for c in _many(data.get("logs_cleared")):
        add("log-cleared", "An event log was cleared", "high", f"{c.get('time')} {c.get('text')}", "Attackers clear logs to hide. If neither you nor a cleaning program did it, run an offline virus scan.", "medium")
    for s in _many(data.get("services")):
        if why := odd(str(s.get("path", ""))):
            add(f"service-{s.get('name')}", f"New service '{s.get('name')}' {why}", "high", f"{s.get('time')} {s.get('path')} as {s.get('account')}", "If you do not know it, stop it in services.msc and scan the file.", "medium")
    for s in _many(data.get("scripts")):
        text = str(s.get("text", ""))
        if (why := odd(text)) or re.search(r"DownloadString|Invoke-Expression|\biex\b|AmsiUtils|VirtualAlloc|Invoke-Mimikatz", text, re.I):
            add("script-suspicious", "Windows marked a PowerShell script as suspicious", "medium", f"{s.get('time')} {s.get('path') or '(typed or passed in)'}: {' '.join(text.split())[:300]}", "Check whether you or one of your programs ran it. " + (f"It {why}." if why else "It uses techniques that malware uses too."), "low")
    for kind, title in (("autostart", "Autostart entry"), ("tasks", "Scheduled task")):
        for e in _many(data.get(kind)):
            if why := odd(str(e.get("command", ""))):
                place = "Settings > Apps > Startup" if kind == "autostart" else "the Task Scheduler"
                add(f"{kind}-{e.get('name')}", f"{title} '{e.get('name')}' {why}", "high", f"{e.get('where') or e.get('author') or ''} {e.get('command')}".strip(), f"If you do not know it, switch it off in {place} and scan the file.", "medium")
    if (last := (data.get("updates") or {}).get("last")) and (days := (time.time() - time.mktime(time.strptime(last, "%Y-%m-%d"))) / 86400) > 60:
        add("updates-old", f"No Windows update for {int(days)} days", "medium", f"Last update: {last}", "Open Settings > Windows Update. Security updates come every month.", "medium")
    return out


def own_warnings(app: Jarvis, hours: float) -> list[dict[str, Any]]:
    """What JARVIS itself noticed: attempts to give it orders through content, and refused actions."""
    since = time.time() - hours * 3600
    return [e for e in app.audit.search(kind="security", limit=200) if e["ts"] >= since and e.get("status") in ("warning", "blocked")]


def facts(data: dict[str, Any], hours: float) -> list[str]:
    """What was looked at, in words, so 'nothing found' has a meaning."""
    out = []
    if av := data.get("antivirus"):
        out.append(f"Virus protection: {'on' if av.get('realtime') else 'off'}, definitions {av.get('signature_days')} days old")
    if fw := _many(data.get("firewall")):
        out.append("Firewall: " + ", ".join(f"{p['name']} {'on' if p['enabled'] else 'OFF'}" for p in fw))
    for key, label in (("detections", "threats found by Defender"), ("failed_logons", "failed sign-ins"), ("services", "new services"), ("scripts", "PowerShell scripts marked by Windows"), ("logs_cleared", "cleared logs")):
        if key in data:
            out.append(f"{len(_many(data[key]))} {label} in the last {hours:g} hours")
    for key, label in (("autostart", "programs start with Windows"), ("tasks", "scheduled tasks of other programs")):
        if key in data:
            out.append(f"{len(_many(data[key]))} {label}")
    if (data.get("updates") or {}).get("last"):
        out.append(f"Last Windows update: {data['updates']['last']}")
    return out


def not_read(data: dict[str, Any]) -> dict[str, str]:
    names = {"antivirus": "Defender status", "detections": "Defender log", "firewall": "firewall", "failed_logons": "sign-in log", "logs_cleared": "system log", "services": "service log", "scripts": "PowerShell log", "autostart": "autostart entries", "tasks": "scheduled tasks", "updates": "update history", "windows": "Windows logs"}
    return {names.get(k, k): " ".join(str(v).split())[:200] for k, v in (data.get("unavailable") or {}).items()}


__all__ = ["collect", "facts", "judge", "not_read", "odd", "own_warnings"]
