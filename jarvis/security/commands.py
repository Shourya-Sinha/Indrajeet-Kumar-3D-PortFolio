"""Says what a shell command does, so that the owner is asked about everything that does more than read.

Only what is known to be harmless counts as reading: a known program, without options that write or start something,
without code nested in its arguments, and only with files JARVIS may read. The line is taken apart the way the shell
that runs it does. Where that is not certain, the command does not count as reading.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from glob import iglob
from itertools import islice
from pathlib import Path

from .levels import Level, PolicyDenied
from .paths import PathPolicy, is_network_path
from .repos import names_programs, shown_files, top_folder

# Never run, whoever asks. The owner can still do these by hand.
_FORBIDDEN: list[tuple[re.Pattern[str], str]] = [
    (re.compile(p, re.I), why)
    for p, why in (
        (r"\b(?:powershell|pwsh)(?:\.exe)?\b.*\s[-/\u2013]e(?:c|n\w*)?\s+[\"']?[A-Za-z0-9+/=]{16,}", "hides what it does in encoded text"),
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
        (r"\b(?:curl|wget|irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\b.*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b", "downloads and runs a script"),
        (r"\bgit\s+push\b.*(?:--force\b|-f\b|--force-with-lease|--mirror|--delete)", "rewrites a remote branch"),
        (r"\bgit\s+(?:reset\s+--hard|clean\s+-\w*f|checkout\s+--\s|restore\s)", "discards local changes"),
        (r"\b(?:drop|truncate)\s+(?:database|schema|table)\b", "destroys database content"),
        (r"-Verb\s+RunAs", "asks for administrator rights"),
        (r"\bfind\b.*\s-(?:delete|exec(?:dir)?|ok(?:dir)?)\b", "acts on every file it finds"),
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
    "iex", "invoke-expression", "sudo", "doas", "pkexec", "runas", "gsudo",
}  # fmt: skip
_WHY = {"iex": "runs text as code", "invoke-expression": "runs text as code", **dict.fromkeys(("sudo", "doas", "pkexec", "runas", "gsudo"), "asks for administrator rights")}
_SHORT_WORDS = {"at", "net", "sc", "reg", "wsl"}  # too common to mean the program when they stand inside other text
# Programs that start the one named in their arguments.
_CARRIERS = {
    "xargs", "env", "nohup", "time", "timeout", "nice", "exec", "command", "builtin", "start", "start-process", "saps", "busybox", "stdbuf", "setsid", "watch",
    "foreach-object", "foreach", "%", "forfiles", "call", "powershell", "pwsh", "cmd", "bash", "sh", "zsh", "dash", ".", "source", "invoke-command", "icm",
}  # fmt: skip

_READ_HEADS = {
    "ls", "dir", "pwd", "echo", "cat", "type", "head", "tail", "more", "wc", "sort", "uniq", "cut", "findstr", "find", "grep", "rg", "where", "which", "whoami",
    "hostname", "date", "tree", "ver", "uname", "df", "du", "free", "uptime", "ps", "tasklist", "systeminfo", "netstat", "ss", "stat", "file", "basename", "dirname",
    "realpath", "readlink", "sha256sum", "md5sum", "cls", "clear", "id", "groups", "nproc", "lscpu", "lsblk", "diff", "cmp", "ipconfig", "sed",
    "get-childitem", "gci", "get-content", "gc", "get-process", "gps", "get-location", "gl", "get-date", "get-item", "gi", "test-path", "get-computerinfo", "get-volume",
    "get-psdrive", "get-netipaddress", "get-nettcpconnection", "get-service", "select-string", "sls", "select-object", "select", "where-object", "sort-object",
    "measure-object", "measure", "format-table", "ft", "format-list", "fl", "out-string", "convertto-json", "get-command", "gcm", "get-help", "get-filehash",
    "resolve-path", "split-path", "join-path", "get-hotfix", "get-uptime", "write-output", "write-host",
}  # fmt: skip
_SHOWS = {"cat", "type", "head", "tail", "more", "sort", "uniq", "cut", "findstr", "grep", "rg", "get-content", "gc", "select-string", "sls", "diff", "cmp", "sed"}  # what is inside files
_LISTS = {"get-childitem", "gci", "dir", "ls", "get-item", "gi", "resolve-path"}  # in PowerShell their files can be handed on to one of the above

# Arguments with which a reading program writes, changes or starts something. Long options can be shortened, short ones joined.
_ACTS: dict[str, re.Pattern[str]] = {
    name: re.compile(pattern)
    for names, pattern in {
        "sort": r"-\w*[oT]|--(?:o|t|co|fi)|/[otOT]",  # --files0-from names files to read
        "findstr": r"(?i)[-/]f:",
        "find": r"-(?:exec|ok|delete|fprint|fls|files0)",
        "rg": r"--(?:pre(?:$|=)|hostname-bin)",
        "tree": r"-\w*[oR]|--output",
        "file": r"-\w*C|--c(?:o|$)",
        "date": r"-\w*s|--s|\d{8}|\d+[-./]\d+[-./]\d",
        "hostname": r"(?!-(?:[AdfiIsy]|-fqdn|-all-ip-addresses|-ip-address|-short|-long|-domain)$)",
        "ss": r"-\w*[KD]|--(?:k|di)",
        "ipconfig": r"(?!/(?:all|displaydns|allcompartments)$)",
        "tasklist systeminfo": r"(?i)[/-][sup](?::|$)",  # another computer
        "get-help": r"(?i)-(?:o|sh)",
        "npm": r"(?!--(?:depth(?:=\d+)?|all|json|long|parseable|global|prod|production|dev|link|omit(?:=\w+)?|include(?:=\w+)?)$|-[gal]$|\d+$|[@\w][\w./@^~-]*$)",
        "pip pip3": r"(?!--(?:format(?:=\w+)?|not-required|local|user|verbose|files)$|-[lfv]$|[\w.-]+$)",
    }.items()
    for name in names.split()
}
_OTHER_COMPUTER = {"get-process", "gps", "ps", "get-service", "get-hotfix", "get-nettcpconnection", "get-netipaddress", "get-volume"}  # with -ComputerName or -CimSession
_KEEPS = re.compile(r"(?i)-(?:[oepwi]v|outv|errorv|pi|warningv|informationv)")  # PowerShell stores the result under this name, which can be a file or a function
_SORT_OBJECT = re.compile(r"(?i)-(?:property|descending|desc|unique|top|bottom|stable|casesensitive|culture)$|[^-/]")

_GIT_READS = {
    "status", "diff", "log", "show", "blame", "ls-files", "ls-tree", "describe", "rev-parse", "rev-list", "shortlog", "whatchanged", "grep", "merge-base",
    "show-ref", "for-each-ref", "cherry", "count-objects",
}  # fmt: skip
_READ_SUBCOMMANDS: dict[str, set[str]] = {
    "npm": {"ls", "list", "explain"}, "pip": {"list", "show", "freeze", "check"}, "pip3": {"list", "show", "freeze", "check"},
    "docker": {"ps", "images", "version", "info", "stats"}, "flutter": {"doctor", "devices"}, "ollama": {"list", "ps", "show"},
}  # fmt: skip
# Programs whose version may be asked. Others are left out because a project can bring its own copy, or because -v means something else.
_VERSIONED = {
    "python", "python3", "py", "node", "npm", "npx", "deno", "bun", "java", "javac", "go", "gcc", "g++", "clang", "clang++", "cmake", "make", "docker", "docker-compose",
    "git", "gh", "ssh", "openssl", "curl", "wget", "psql", "mysql", "sqlite3", "mongosh", "redis-server", "ffmpeg", "pwsh", "bash", "code", "ollama", "pip", "pip3", "uv",
    "gitleaks", "trivy", "nmap", "tsc", "flutter", "dart", "php", "ruby", "perl",
}  # fmt: skip
_VERSION_FLAGS = {"--version", "-version", "version", "-V", "-v", "--help", "-h", "/?"}
_NETWORK = {
    "curl", "wget", "iwr", "irm", "invoke-webrequest", "invoke-restmethod", "ssh", "scp", "sftp", "ftp", "nc", "ncat", "telnet", "rsync", "nslookup", "dig", "host",
    "resolve-dnsname", "ping", "test-connection", "test-netconnection", "tracert", "traceroute",
}  # fmt: skip
_SWITCHED = {"whoami", "tasklist", "systeminfo", "findstr", "find", "where", "tree", "sort", "more", "ipconfig", "netstat"}  # Windows programs with /options
_CMD_ITSELF = {"dir", "type", "echo", "cd", "chdir", "date", "ver", "cls"}  # cmd looks for every other program in the current folder first
_OTHER_DRIVE = re.compile(r"^(?:HK(?:LM|CU|CR|CC|U)|Registry|Cert|WSMan|Env|Function|Variable|Alias|HKEY_\w+)(?:::?|\\)", re.I)
_OPENS = {"get-content", "gc", "cat", "type", "select-string", "sls"}
# When these programs look through whole folders, and which of their options take no value of their own.
_SEARCHES = {"grep": r"-\w*[rR]|--(?:dereference-)?r|--di", "findstr": r"(?i)[-/][a-z]*s", **dict.fromkeys(_LISTS, r"(?i)-(?:r|dep|s$)")}
_FLAGS = {"grep": re.compile(r"-[rRnilwhHosvcEFGPaLqxy]+|--(?:include|exclude|exclude-dir|colou?r)=.*"), "rg": re.compile(r"-[nilwHsvcFPaSNIquUxzpo.]+|--(?:hidden|no-ignore)")}
_BIG_FOLDERS = {"node_modules", ".venv", "venv", "site-packages", "__pycache__", ".git", "dist", "build", "target"}  # not where the owner keeps keys
_MOST_FILES = 20_000

_KINDS = {"powershell": "powershell", "pwsh": "powershell", "cmd": "cmd", "bash": "bash", "sh": "bash"}
_SINGLE = {"bash": "'", "powershell": "'\u2018\u2019\u201a\u201b", "cmd": ""}  # PowerShell takes typographic quotes too, cmd knows no single ones
_DOUBLE = {"bash": '"', "powershell": '"\u201c\u201d\u201e', "cmd": '"'}
_ONLY_A_DOLLAR = {  # not a variable
    "bash": re.compile(r"\$(?=[\s\"'|)/.,:;\\%+=~<>&\]}]|$)"),
    "powershell": re.compile(r"\$(?:(?=[\s\"'|)/.,:;\\%+=~<>&\]}]|$)|(?<=[\s:=]\$)(?:true|false|null)(?=[\s;|)]|$))", re.I),
}
_NOWHERE = re.compile(r">?\|?(?:&(?:\d+|-)|[ \t]*(?:/dev/null|\$null|nul))(?=[\s;|&<>)]|$)", re.I)


@dataclass(slots=True)
class CommandVerdict:
    level: Level
    reason: str
    head: str
    deny: str = ""
    network: bool = False


@dataclass(slots=True)
class Line:
    """A command line, taken apart: the words of each command in it, without their quotes."""

    commands: list[list[str]] = field(default_factory=lambda: [[]])
    unclear: str = ""  # why it can do more than its words say
    nested: bool = False
    writes: bool = False


def take_apart(text: str, kind: str) -> Line:
    line, quote, i = Line(), "", 0
    word: list[str] | None = None
    single, double = _SINGLE[kind], _DOUBLE[kind]
    if any(c not in " \t\r\n" and (c.isspace() or unicodedata.category(c) in ("Cc", "Cf")) for c in text):
        line.unclear = "contains invisible characters"
    if kind == "cmd" and re.search(r"%[^%\s]+%|![^!\s]+!|\^", text):
        line.unclear = "contains variables or escape characters"

    def end_word() -> None:
        nonlocal word
        if word is not None:
            line.commands[-1].append("".join(word))
        word = None

    def add(part: str) -> None:
        nonlocal word
        word = word if word is not None else []
        word.append(part)

    def nested() -> None:
        line.nested, line.unclear = True, line.unclear or "contains nested code"

    while i < len(text):
        ch, after = text[i], text[i + 1 : i + 2]
        i += 1
        if quote:
            if ch in (single if quote == "'" else double):
                if kind == "powershell" and after and after in (single if quote == "'" else double):  # doubled: the character itself
                    add(ch)
                    i += 1
                else:
                    quote = ""
                continue
            if quote == '"' and kind != "cmd":
                if ch == "\\" and kind == "bash" and after and after in '"\\$`':
                    add(after)
                    i += 1
                    continue
                if ch == "`" or (ch == "$" and after in ("(", "{")):
                    nested()
                elif ch == "$" and not _ONLY_A_DOLLAR[kind].match(text, i - 1):
                    line.unclear = line.unclear or "contains a variable"
            add(ch)
        elif ch in " \t":
            end_word()
        elif ch in "\r\n|&" or (ch == ";" and kind != "cmd"):
            end_word()
            if not (ch == "&" and after == ">"):  # bash: &> sends everything to a file
                line.commands.append([])
        elif ch in single or ch in double:
            if kind == "powershell" and word == ["@"]:
                line.unclear = line.unclear or "contains a text block"
            quote = "'" if ch in single else '"'
            add("")
        elif ch == "#" and word is None and kind != "cmd":
            i = next((n for n in range(i, len(text)) if text[n] in "\r\n"), len(text))
        elif ch == "\\" and kind == "bash":
            if after in ("", "\n", "\r"):
                line.unclear = line.unclear or "ends in the middle"
            add(after)
            i += 1
        elif ch == "`" and kind == "powershell":
            line.unclear = line.unclear or "contains escape characters"
        elif ch in "(){}" or (ch == "`" and kind == "bash"):
            end_word()
            nested()
        elif ch == ">":
            if word is not None and re.fullmatch(r"\d+|\*", "".join(word)):
                word = None  # the 2 of 2>
            end_word()
            if match := _NOWHERE.match(text, i):
                i = match.end()
            else:
                line.writes = True
                while text[i : i + 1] in (">", "|", "&"):
                    i += 1
        elif ch == "<":
            end_word()  # the file to read follows as a word
            if kind == "powershell" or after in ("<", "&", "("):
                line.unclear = line.unclear or "contains a text block"
        elif kind == "cmd" and ch in ";,=":
            end_word()
        else:
            if ch == "$" and kind != "cmd" and (after in ("'", '"') or not _ONLY_A_DOLLAR[kind].match(text, i - 1)):
                line.unclear = line.unclear or "contains a variable"
            add(ch)
    if quote:
        line.unclear = line.unclear or "has an open quote"
    end_word()
    line.commands = [c for c in line.commands if c]
    return line


def _program(words: list[str]) -> tuple[str, list[str], bool]:
    """(name, arguments, whether it was called by its plain name). ./ls can be any program, and NAME=value in front can change what one does."""
    rest = words
    while rest and re.match(r"\w+=", rest[0]):
        rest = rest[1:]
    if not rest:
        return "", [], False
    name = re.split(r"[\\/]", rest[0])[-1].lower()
    plain = len(rest) == len(words) and name == rest[0].lower() and not name.endswith((".ps1", ".bat"))
    return re.sub(r"\.(?:exe|cmd|bat|com|ps1)$", "", name), rest[1:], plain


def _pieces(word: str) -> list[str]:
    """The values inside one argument: --file=path, -Path:path, /f:path, file=@path, a,b, FileSystem::path."""
    word = re.sub(r"^(?:-{1,2}[A-Za-z][\w-]*|/[A-Za-z]{1,2}):", "", word)
    word = re.sub(r"^(?:[\w.]+\\)?FileSystem::", "", word, flags=re.I)
    return [p for p in dict.fromkeys((word, *re.split(r"[=@,;]+", word))) if p and p.lower() not in ("/dev/null", "nul", "$null")]


def _only_reads(name: str, args: list[str], kind: str) -> bool:
    if name in _VERSIONED and len(args) == 1 and args[0] in _VERSION_FLAGS:
        return True
    if name == "git":
        return _git_reads(args)
    if name == "sort" and kind == "powershell":
        return all(_SORT_OBJECT.match(a) for a in args)
    if name == "sed":  # only: print these lines
        return len(args) > 1 and args[0] == "-n" and bool(re.fullmatch(r"\d+(?:,(?:\d+|\$))?p", args[1])) and not any(a.startswith("-") for a in args[2:])
    if (acts := _ACTS.get(name)) and any(acts.match(a) for a in args):
        return False
    if name == "uniq" and len([a for a in args if not a.startswith("-")]) > 1:
        return False  # the second file is where the result is written
    if kind == "powershell" and any((re.match(r"(?i)-c", a) and name in _OTHER_COMPUTER) or _KEEPS.match(a) for a in args):
        return False
    return name in _READ_HEADS or (bool(args) and args[0] in _READ_SUBCOMMANDS.get(name, ()))


def _git_reads(args: list[str]) -> bool:
    while args and args[0] in ("--no-pager", "-P", "--no-optional-locks"):
        args = args[1:]
    if not args:
        return True
    sub, rest = args[0], args[1:]
    if any(re.match(r"--(?:o[up]|ex)", a) for a in rest) or (sub == "grep" and any(re.match(r"-\w*O", a) for a in rest)):
        return False  # writes a file or starts a program
    if sub in ("branch", "remote", "tag"):
        return all(a in {"-a", "-v", "-vv", "-r", "--list", "-l", "--all", "--show-current"} for a in rest)
    if sub == "stash":
        return rest[:1] in (["list"], ["show"])
    if sub == "reflog":
        return all(a == "show" or a.startswith("-") for a in rest)
    return sub in _GIT_READS


def _outside(piece: str, name: str, kind: str, paths: PathPolicy, here: Path | None) -> bool:
    """Whether an argument leads to a file JARVIS may not read."""
    if kind != "bash" and re.fullmatch(r"/[A-Za-z?]\w*" if name in _SWITCHED or kind == "cmd" else r"/[A-Za-z?]{1,2}", piece):
        return False  # a switch such as /s
    if os.name != "nt" and kind != "bash":
        if re.match(r"[A-Za-z]:[\\/]", piece):
            return True  # a drive of Windows
        piece = piece.replace("\\", "/")
    if re.match(r"[A-Za-z]:|[\\/]|~", piece):
        return not paths.allowed(piece)
    if here is None:
        return ".." in re.split(r"[\\/]", piece)
    try:
        real = ".." in re.split(r"[\\/]", piece) or (here / piece).exists()  # a link may lead elsewhere
    except (OSError, ValueError):
        return False  # not the name of a file
    return real and not paths.allowed(piece, base=here)


def _named_files(name: str, args: list[str]) -> tuple[list[str], list[str], bool]:
    """(files and folders the arguments name, patterns that limit a search, whether nothing else is searched)"""
    given = [a for a in args if not a.startswith("-")]
    if name == "findstr":
        given = [a for a in given if not a.startswith("/")]
        if not any(re.match(r"(?i)[-/][cg]:", a) for a in args):
            given = given[1:]  # the first one is the text to look for
        return given, [re.split(r"[\\/]", a)[-1] for a in given], False
    if name in _FLAGS:
        sure = all(_FLAGS[name].fullmatch(a) for a in args if a.startswith("-"))
        return given[1:] if sure else given, [a[10:] for a in args if a.startswith("--include=")], sure
    if name in _LISTS:
        given, only = [], []
        for before, a in zip(["", *args], args, strict=False):
            if match := re.match(r"(?i)-(?:fi|inc)\w*:(.+)", a):
                only.append(match[1])
            elif re.match(r"(?i)-(?:fi|inc)", before):
                only += _pieces(a)
            elif not a.startswith("-") and not re.match(r"(?i)-(?:exc|dep|at)", before):
                given.append(a)
        return given, only, True
    return given, [], True


def _shown_along(name: str, args: list[str], kind: str, paths: PathPolicy, here: Path) -> str:
    """Why a pattern like *.txt, or a search through whole folders, would show more than JARVIS may read."""

    def protected(path: Path) -> str:
        return f"would also show {os.path.relpath(path, here) if path.is_relative_to(here) else path}, which is protected or outside the folders you authorized"

    given, only, complete = _named_files(name, args)
    deep = name == "rg" or ((option := _SEARCHES.get(name)) is not None and any(re.match(option, a) for a in args))
    if deep and name in _LISTS:  # dir *.txt -Recurse looks for *.txt everywhere below
        only += [re.split(r"[\\/]", g)[-1] for g in given if re.search(r"[*?\[]", g)]
        given = [re.split(r"[*?\[]", g)[0].rpartition("/")[0] or "." if re.search(r"[*?\[]", g) else g for g in (g.replace("\\", "/") for g in given)]
    deep = deep or (name == "diff" and any(_is_folder(here / g) for g in given))  # compares all files in both
    folders = [] if given and complete else [here]
    for value in dict.fromkeys(p for a in given for p in _pieces(a)):
        for found in islice(iglob(value, root_dir=here, recursive=True, include_hidden=kind != "bash"), _MOST_FILES) if re.search(r"[*?\[]", value) else (value,):
            path = here / found
            if _is_folder(path):
                folders.append(path)
            elif not paths.allowed(str(path)):
                return protected(path)
    if deep:
        everything = name != "rg" or any(re.match(r"-\w*[u.]|--(?:hidden|no-ignore|unrestricted)", a) for a in args)
        files = (path for folder in folders for path in _below(folder, everything))
    elif name in _LISTS:
        files = (path for folder in folders for path in folder.iterdir())
    else:
        return ""
    for number, path in enumerate(files):
        if number > _MOST_FILES:
            return "searches more files than JARVIS can look through first"
        if (paths.is_sensitive(str(path)) and (not only or any(fnmatchcase(path.name.lower(), o.lower()) for o in only))) or (path.is_symlink() and not paths.allowed(str(path))):
            return protected(path)
    return ""


def _git_shows(args: list[str], paths: PathPolicy, here: Path) -> str:
    """Why a comparison, a commit or a search in Git would show a protected file, such as a committed .env."""
    args = [a for a in args if a not in ("--no-pager", "-P", "--no-optional-locks")]
    sub, rest = (args or [""])[0], args[1:]
    if sub in ("stash", "reflog") and rest[:1] in (["show"], ["list"]):
        sub, rest = f"{sub} {rest[0]}", rest[1:]
    only_names = any(re.match(r"--(?:stat|name-|shortstat|numstat|summary|quiet|dirstat|compact)", a) for a in rest) and not any(re.match(r"-\w*[pu]|--patch", a) for a in rest)
    history = ("log", "whatchanged", "reflog", "reflog show", "stash list")
    if sub not in ("diff", "show", "stash show", "grep", *history) or only_names:
        return ""
    if sub in history and not any(re.match(r"-\w*[puUL]|-(?:c|m)$|--(?:p|u|cc|di|fu|w|remerge)", a) for a in rest):
        return ""  # only messages and names
    names = shown_files(here, sub, rest)
    if names is None:
        return "shows files of the repository that JARVIS cannot name in advance"
    base = here if sub == "grep" or "--relative" in rest else top_folder(here)
    hidden = next((n for n in names if not paths.allowed(str(base / n))), "")
    return f"would also show {hidden}, which is protected or outside the folders you authorized" if hidden else ""


def _is_folder(path: Path) -> bool:
    try:
        return path.is_dir()
    except (OSError, ValueError):
        return False


def _below(folder: Path, everything: bool) -> Iterator[Path]:
    for base, folders, files in os.walk(folder):
        yield from (Path(base, name) for name in folders if os.path.islink(os.path.join(base, name)))
        if everything and ".git" in folders:
            yield Path(base, ".git", "config")  # can hold the password for the server
        folders[:] = [f for f in folders if f.lower() not in _BIG_FOLDERS and (everything or not f.startswith("."))]
        yield from (Path(base, name) for name in files if everything or not name.startswith("."))


def classify(command: str, paths: PathPolicy, shell: str = "", folder: Path | None = None) -> CommandVerdict:
    """`shell` is the one that will run the command; without it the strictest answer of all shells counts.
    `folder` is where the command starts, if that is known."""
    kinds = [_KINDS[shell]] if shell else list(dict.fromkeys(_KINDS.values()))
    return max((_classify(command.strip(), paths, kind, folder) for kind in kinds), key=lambda v: (bool(v.deny), v.level))


def _classify(text: str, paths: PathPolicy, kind: str, here: Path | None) -> CommandVerdict:
    line = take_apart(text, kind)
    if not line.commands:
        return CommandVerdict(Level.CRITICAL, "empty command", "", deny="The command is empty.")
    programs = [_program(words) for words in line.commands]
    first = programs[0][0]
    plain = " ; ".join(" ".join(words) for words in line.commands)  # without quotes, which can hide a name
    network = any(name in _NETWORK for name, _, _ in programs) or bool(re.search(r"\b(?:https?|ftp|ssh)://", text, re.I))

    for pattern, why in _FORBIDDEN:
        if pattern.search(text) or pattern.search(plain):
            return CommandVerdict(Level.CRITICAL, why, first, f"This command {why}. JARVIS never runs it.", network)
    named = [piece for words in line.commands for word in words for piece in _pieces(word)]
    for piece in named:
        if any(paths.is_sensitive(part) for part in {piece, *piece.split(":")} if part):
            return CommandVerdict(Level.CRITICAL, "touches a protected file", first, f"The command names a protected file ({piece[:80]}).", network)

    for name, args, _ in programs:
        inner = [w.lower() for a in args for w in re.findall(r"[\w-]+", a)] if name in _CARRIERS else []
        for word in (name, *(w for w in inner if w not in _SHORT_WORDS)):
            if word in _CRITICAL_HEADS:
                return CommandVerdict(Level.CRITICAL, _WHY.get(word, f"'{word}' can delete data or change the system"), word, network=network)
    for pattern, why in _CRITICAL:
        if pattern.search(text) or pattern.search(plain):
            return CommandVerdict(Level.CRITICAL, why, first, network=network)
    if line.nested:
        for word in re.findall(r"[\w-]+", text.lower()):
            if word in _CRITICAL_HEADS and word not in _SHORT_WORDS:
                return CommandVerdict(Level.CRITICAL, _WHY.get(word, f"'{word}' can delete data or change the system"), word, network=network)
    if any(re.match(r"[\"']*[\\/]{2}[\w?.@-]+[\\/]", piece) and is_network_path(piece) for piece in named):
        return CommandVerdict(Level.ELEVATED, "opens a network folder, which signs in to that server with your Windows account", first, network=True)

    if here is None and kind == "bash" and re.search(r"![\w!?#$*^:-]", text):
        line.unclear = line.unclear or "can repeat an earlier command"
    reason = line.unclear or ("writes its output to a file" if line.writes else "") or _more_than_reading(programs, kind, paths, here)
    return CommandVerdict(Level.ELEVATED if reason else Level.NORMAL, reason or "reads information only", first, network=network)


def _more_than_reading(programs: list[tuple[str, list[str], bool]], kind: str, paths: PathPolicy, here: Path | None) -> str:
    """Why the owner has to be asked, or nothing."""
    known_folder = here is not None
    handed_on = kind == "powershell" and any(name in _OPENS for name, _, _ in programs)  # dir | gc shows what is in the files
    for name, args, plain in programs:
        if name in ("cd", "chdir") and plain:
            target = [a for a in args if a.lower() != "/d"]
            if len(target) != 1 or target[0] == "-":
                return "goes to another folder"
            if _outside(target[0], name, kind, paths, here):
                return "reads outside the folders you authorized"
            try:
                here = paths.resolve(target[0], here) if here else None
            except PolicyDenied:
                return "goes to another folder"
            continue
        if not plain or not _only_reads(name, args, kind):
            return f"'{name}' can do more than read with these arguments" if plain and (name in _READ_HEADS or name == "git") else f"'{name}' runs a program"
        pieces = [p for a in args for p in _pieces(a)]
        if any(_OTHER_DRIVE.match(p) for p in pieces):
            return "reads the registry, certificates or environment settings"
        if any(_outside(p, name, kind, paths, here) for p in pieces):
            return "reads outside the folders you authorized, or a protected file"
        if not known_folder:
            if name in _SHOWS and any(not re.match(r"[-/]", a) for a in args):
                return "reads a file in a folder JARVIS does not know"
            if name == "git" and args[:1] not in ([], ["--version"], ["version"]):
                return "runs Git in a folder JARVIS does not know, and a repository can name programs that Git starts"
            if kind == "cmd" and name not in _CMD_ITSELF:
                return f"cmd may start a '{name}' from the folder it is in"
        if here is not None:
            if name == "git" and names_programs(here):
                return "makes Git start programs that this repository names in its own settings"
            if name == "git" and (why := _git_shows(args, paths, here)):
                return why
            if (name in _SHOWS or (handed_on and name in _LISTS)) and (why := _shown_along(name, args, kind, paths, here)):
                return why
    return ""
