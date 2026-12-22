"""Classifies shell commands by effect. Unknown commands are never treated as harmless."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .levels import Level
from .paths import PathPolicy, is_network_path

# Never run, whoever asks. The owner can still do these by hand.
_FORBIDDEN: list[tuple[re.Pattern[str], str]] = [
    (re.compile(p, re.I), why)
    for p, why in (
        (r"(?:^|\s)-e(?:nc(?:odedcommand)?|c)?\s+[A-Za-z0-9+/=]{24,}", "encoded commands hide what they do"),
        (r"\b(?:Set|Add)-MpPreference\b|DisableRealtimeMonitoring|DisableAntiSpyware", "changes antivirus protection"),
        (r"\b(?:sc(?:\.exe)?\s+(?:stop|delete|config)|Stop-Service|Set-Service)\s+[\"']?(?:WinDefend|MpsSvc|Sense|WdNisSvc|wscsvc)", "stops a protection service"),
        (r"\bnetsh\s+(?:adv)?firewall\s+set\b.*\b(?:state\s+off|opmode\s+(?:mode\s*=\s*)?disable)", "turns the firewall off"),
        (r"\bSet-NetFirewallProfile\b.*-Enabled\s+\$?(?:false|0)", "turns the firewall off"),
        (r"\bufw\s+disable\b|\biptables\s+(?:-F|--flush)|\bsetenforce\s+0\b", "turns a protection off"),
        (r"mimikatz|\blsass\b|\breg(?:\.exe)?\s+save\s+hk(?:lm|ey_local_machine)\\(?:sam|security|system)|\bntdsutil\b", "extracts system credentials"),
        (r"\bvssadmin\b.*\bdelete\b|\bwbadmin\b.*\bdelete\b|\bwevtutil\s+(?:cl|clear-log)\b|\bClear-EventLog\b", "destroys backups or logs"),
        (r"\bbcdedit\b|\bdiskpart\b|\bmkfs(?:\.\w+)?\b|\bdd\b.*\bof=/dev/|\bformat(?:\.com)?\s+[a-z]:|\bFormat-Volume\b|\bClear-Disk\b", "can make the disk or system unusable"),
        (r"\brm\s+(?:-\w+\s+)*-?\w*[rf]\w*\s+(?:-\S+\s+)*[\"']?(?:/|~|\$HOME|/\*|~/\*)[\"']?(?:\s|$)", "deletes a whole drive or home folder"),
        (r"\b(?:Remove-Item|ri|rd|rmdir|del|erase)\b.*[\"']?\b[a-z]:\\?[\"']?(?:\s|$|\*)", "deletes a whole drive"),
        (r":\(\)\s*\{\s*:\|:&\s*\}\s*;\s*:", "is a fork bomb"),
    )
]

_CRITICAL: list[tuple[re.Pattern[str], str]] = [
    (re.compile(p, re.I), why)
    for p, why in (
        (r"\b(?:iex|Invoke-Expression)\b", "runs text as code"),
        (r"\b(?:curl|wget|irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\b.*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b", "downloads and runs a script"),
        (r"\bgit\s+push\b.*(?:--force\b|-f\b|--force-with-lease|--mirror|--delete)", "rewrites a remote branch"),
        (r"\bgit\s+(?:reset\s+--hard|clean\s+-\w*f|checkout\s+--\s|restore\s)", "discards local changes"),
        (r"\b(?:drop|truncate)\s+(?:database|schema|table)\b", "destroys database content"),
        (r"-Verb\s+RunAs|\brunas\b|\bsudo\b|\bpkexec\b|\bgsudo\b", "asks for administrator rights"),
        (r"\bfind\b.*\s-(?:delete|exec(?:dir)?|ok)\b", "acts on every file it finds"),
        (r"\bdocker\s+(?:system|volume|image|container)\s+prune\b|\bkubectl\s+delete\b|\bterraform\s+destroy\b", "deletes infrastructure"),
        (r"\b(?:npm|pnpm|yarn|cargo|twine|dotnet\s+nuget)\s+(?:publish|upload|push)\b", "publishes a package"),
    )
]

_CRITICAL_HEADS = {
    "rm", "del", "erase", "rmdir", "rd", "ri", "remove-item", "shred", "sdelete", "shutdown", "reboot", "poweroff", "halt",
    "restart-computer", "stop-computer", "logoff", "taskkill", "kill", "pkill", "killall", "stop-process", "spps", "reg", "regedit",
    "netsh", "sc", "stop-service", "set-service", "remove-service", "new-netfirewallrule", "set-netfirewallrule",
    "remove-netfirewallrule", "ufw", "iptables", "nft", "schtasks", "register-scheduledtask", "crontab", "at",
    "set-executionpolicy", "icacls", "takeown", "cacls", "net", "net1", "useradd", "userdel", "usermod", "passwd", "new-localuser",
    "remove-localuser", "add-localgroupmember", "disable-windowsoptionalfeature", "enable-windowsoptionalfeature", "dism",
    "mountvol", "fdisk", "parted", "cipher", "wsl", "msiexec", "certutil", "bitsadmin", "mshta", "rundll32", "regsvr32",
}

_READ_HEADS = {
    "ls", "dir", "pwd", "cd", "chdir", "echo", "cat", "type", "head", "tail", "more", "less", "wc", "sort", "uniq", "cut", "findstr", "find",
    "grep", "rg", "where", "where.exe", "which", "whoami", "hostname", "date", "tree", "ver", "uname", "df", "du", "free", "uptime", "ps",
    "tasklist", "systeminfo", "netstat", "ss", "nslookup", "stat", "file", "basename", "dirname", "realpath", "sha256sum", "md5sum", "cls", "clear",
    "get-childitem", "gci", "get-content", "gc", "get-process", "gps", "get-location", "gl", "get-date", "get-item", "gi", "test-path",
    "get-computerinfo", "get-volume", "get-psdrive", "get-netipaddress", "get-nettcpconnection", "get-service", "select-string", "sls",
    "select-object", "select", "where-object", "sort-object", "measure-object", "measure", "format-table", "ft", "format-list", "fl",
    "out-string", "convertto-json", "get-command", "gcm", "get-help", "get-filehash", "resolve-path", "get-hotfix", "get-uptime", "write-output",
}
_READ_SUBCOMMANDS: dict[str, set[str]] = {
    "git": {"status", "diff", "log", "show", "blame", "ls-files", "describe", "rev-parse", "shortlog", "reflog", "whatchanged", "grep"},
    "npm": {"ls", "list", "outdated", "view", "explain"}, "pnpm": {"ls", "list", "outdated"}, "yarn": {"list", "why"},
    "pip": {"list", "show", "freeze", "check"}, "pip3": {"list", "show", "freeze", "check"},
    "docker": {"ps", "images", "version", "info", "stats"}, "flutter": {"doctor", "devices"}, "ollama": {"list", "ps", "show"},
}
_VERSION_FLAGS = {"--version", "-v", "-V", "-version", "version", "/?", "--help", "-h"}


@dataclass(slots=True)
class CommandVerdict:
    level: Level
    reason: str
    head: str
    deny: str = ""


def split_segments(command: str) -> list[str]:
    """Split on ; && || | & and newlines outside quotes."""
    parts, buf, quote, i = [], [], "", 0
    while i < len(command):
        ch = command[i]
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch in ";|&\n\r":
            parts.append("".join(buf))
            buf = []
            while i + 1 < len(command) and command[i + 1] in "|&\n":
                i += 1
        else:
            buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return [p.strip() for p in parts if p.strip()]


def tokens(segment: str) -> list[str]:
    return [t.strip("\"'") for t in re.findall(r"\"[^\"]*\"|'[^']*'|[^\s\"']+", segment)]


def _head(segment: str) -> tuple[str, list[str]]:
    words = tokens(segment)
    while words and (words[0] in ("&", ".") or re.fullmatch(r"\w+=\S*", words[0])):
        words = words[1:]  # call operator, dot-sourcing, VAR=value prefixes
    if not words:
        return "", []
    head = re.split(r"[\\/]", words[0])[-1].lower()
    return re.sub(r"\.(?:exe|cmd|bat|com|ps1)$", "", head), words[1:]


def pieces(word: str) -> list[str]:
    """The values inside one argument: --file=path, -Path:path, /f:path, file=@path, >path, FileSystem::path."""
    word = re.sub(r"^(?:-{1,2}[A-Za-z][\w-]*|/[A-Za-z]{1,2}):", "", word)
    parts = re.split(r"[=<>@,;]+", re.sub(r"^(?:[\w.]+\\)?FileSystem::", "", word, flags=re.I))
    return [p for p in parts if p and p.lower() not in ("/dev/null", "nul", "$null")]


_OTHER_DRIVE = re.compile(r"^(?:HK(?:LM|CU|CR|CC|U)|Registry|Cert|WSMan|Env|HKEY_\w+)(?:::?|\\)", re.I)


def _looks_like_path(word: str) -> bool:
    return bool(re.match(r"^(?:[a-zA-Z]:[\\/]|[\\/]|~|\.\.|%\w+%|\$env:|\$HOME)", word)) and not re.fullmatch(r"/[a-zA-Z?]{1,2}", word)


def classify(command: str, paths: PathPolicy) -> CommandVerdict:
    text = command.strip()
    segments = split_segments(text)
    first = _head(segments[0])[0] if segments else ""
    if not segments:
        return CommandVerdict(Level.CRITICAL, "empty command", "", deny="The command is empty.")

    for pattern, why in _FORBIDDEN:
        if pattern.search(text):
            return CommandVerdict(Level.CRITICAL, why, first, deny=f"This command {why}. JARVIS never runs it.")
    for word in tokens(text):
        for piece in pieces(word):
            if paths.is_sensitive(piece):
                return CommandVerdict(
                    Level.CRITICAL, "touches a protected file", first, deny=f"The command names a protected file ({piece[:80]})."
                )

    for pattern, why in _CRITICAL:
        if pattern.search(text):
            return CommandVerdict(Level.CRITICAL, why, first)
    named = [piece for word in tokens(text) for piece in pieces(word)]
    if any(re.match(r"[\\/]{2}[\w?.-]+[\\/]", piece) and is_network_path(piece) for piece in named):
        return CommandVerdict(Level.ELEVATED, "opens a network folder, which signs in to that server with your Windows account", first)

    nested = bool(re.search(r"\$\(|`|<\(|\{", text))
    redirect = bool(re.search(r"(?<![0-9&=-])>{1,2}(?!&)", re.sub(r"\"[^\"]*\"|'[^']*'|2>&1|[12]?>\s*(?:/dev/null|\$null|nul)\b", "", text)))
    read_only = not nested and not redirect
    reason = "reads information only"
    if nested:
        reason = "contains nested code"
    elif redirect:
        reason = "writes its output to a file"

    for segment in segments:
        head, args = _head(segment)
        if head in _CRITICAL_HEADS:
            return CommandVerdict(Level.CRITICAL, f"'{head}' can delete data or change the system", first)
        if nested:
            for inner in re.findall(r"[\w.-]+", segment):
                if inner.lower() in _CRITICAL_HEADS and inner.lower() not in {"at", "net", "sc", "reg"}:
                    return CommandVerdict(Level.CRITICAL, f"'{inner}' can delete data or change the system", first)
        sub = next((a.lower() for a in args if not a.startswith("-")), "")
        known = (
            head in _READ_HEADS
            or sub in _READ_SUBCOMMANDS.get(head, set())
            or (head == "git" and sub in {"branch", "remote", "tag", "stash"} and _git_listing(sub, args))
            or (bool(args) and len(args) == 1 and args[0] in _VERSION_FLAGS)
        )
        if not known:
            read_only = False
            if reason == "reads information only":
                reason = f"'{head}' runs a program"
        elif read_only and any(_OTHER_DRIVE.match(a) for arg in args for a in pieces(arg)):
            read_only = False
            reason = "reads the registry, certificates or environment settings"
        elif read_only and any(_looks_like_path(a) and not paths.allowed(a) for arg in args for a in pieces(arg)):
            read_only = False
            reason = "reads outside the folders you authorized"

    return CommandVerdict(Level.NORMAL if read_only else Level.ELEVATED, reason, first)


def _git_listing(sub: str, args: list[str]) -> bool:
    rest = [a for a in args if a.lower() != sub]
    if sub == "stash":
        return rest[:1] == ["list"]
    return all(a in {"-a", "-v", "-vv", "-r", "--list", "-l", "--all", "--show-current"} for a in rest)
