"""The scanners. Each adapter runs one real tool and turns its report into findings.

An engine that is missing, switched off or fails says so in the scan result. Nothing is ever filled in for it.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from ..coding.index import language_of, list_files
from ..config.paths import data_file
from ..core.extras import how_to_add
from ..core.net import guarded_client
from ..core.process import clean_env
from ..security.paths import walk
from ..security.repos import git_files, reading_env
from .deps import Package, fixed_versions, next_fix, packages_of, severity_of
from .rules import SECRETS, SEVERITIES, Finding, mask, scan_text

if TYPE_CHECKING:
    from ..runtime import Jarvis

CWE = "https://cwe.mitre.org/data/definitions/{}.html"
MAX_FILE = 1_500_000


class EngineError(Exception):
    """The engine could not do its work. The message tells the owner what to change."""


class EngineTimeout(EngineError):
    pass


class Results(list[Finding]):
    """Findings of an engine that may have been stopped before it was done."""

    partial = ""


class Engines:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self.info: dict[str, dict[str, Any]] = json.loads(data_file("scanners.json").read_text(encoding="utf-8"))
        self._versions: dict[str, tuple[float, str]] = {}

    # -- what is there ------------------------------------------------------------------------
    def program(self, engine: str) -> str | None:
        info = self.info[engine]
        for name in info.get("programs", []):
            beside = Path(sys.executable).parent / (f"{name}.exe" if os.name == "nt" else name)  # installed with pip next to Python
            if beside.is_file():
                return str(beside)
            if found := shutil.which(name):
                return found
        for folder in info.get("folders", []):
            base = Path(os.path.expandvars(folder))
            for name in info.get("programs", []):
                for ending in (".exe", ".bat"):
                    if (base / f"{name}{ending}").is_file():
                        return str(base / f"{name}{ending}")
        return None

    def how(self, engine: str) -> str:
        info = self.info[engine]
        return how_to_add(info["extra"]) if "extra" in info else info.get("install", "")

    def available(self, engine: str) -> tuple[bool, str]:
        info = self.info[engine]
        if engine in self._app.settings.current.security_lab.engines_off:
            return False, "Switched off in the settings."
        if engine in ("osv", "osv-scanner"):
            if self._app.settings.current.routing.local_only:
                return False, "Local-only mode is on, so the names of your dependencies are not looked up online."
            if not self._app.settings.current.security_lab.use_osv:
                return False, "Looking up dependencies online is switched off in the settings."
        if engine == "defender":
            return (True, "") if defender_path() else (False, "Microsoft Defender is part of Windows." if sys.platform != "win32" else "Defender's command line tool was not found.")
        if module := info.get("module"):
            import importlib.util

            return (True, "") if importlib.util.find_spec(module) else (False, f"Not installed. {self.how(engine)}")
        if info.get("programs"):
            return (True, "") if self.program(engine) else (False, f"Not installed. {self.how(engine)}")
        return True, ""

    async def status(self) -> list[dict[str, Any]]:
        async def one(engine: str) -> dict[str, Any]:
            ok, why = self.available(engine)
            return {"id": engine, **{k: v for k, v in self.info[engine].items() if k not in ("programs", "folders", "module")}, "available": ok, "reason": why, "version": await self.version(engine) if ok else ""}

        return list(await asyncio.gather(*(one(e) for e in self.info)))

    async def version(self, engine: str) -> str:
        cached = self._versions.get(engine)
        if cached and time.monotonic() - cached[0] < 600:
            return cached[1]
        text = ""
        if engine == "yara":
            import yara

            text = yara.YARA_VERSION
        elif exe := self.program(engine):
            # ZAP would start its whole Java program to answer, so only the quick ones are asked.
            args = {"semgrep": ["--version", "--disable-version-check"], "gitleaks": ["version"], "trivy": ["--version"], "osv-scanner": ["--version"], "nmap": ["-V"], "nuclei": ["-version", "-duc"]}.get(engine)
            if args:
                result = await self._app.processes.run([exe, *args], timeout=20, env=self._env())
                found = re.search(r"\d+\.\d+[\w.]*", result.output)
                text = found[0] if found else ""
        self._versions[engine] = (time.monotonic(), text)
        return text

    @staticmethod
    def _env(root: Path | None = None) -> dict[str, str]:
        """Scanners call Git themselves, so what the scanned repository names in its settings is switched off for them too."""
        quiet = reading_env(root if root.is_dir() else root.parent) if root else {}
        return clean_env(extra={**quiet, "SEMGREP_ENABLE_VERSION_CHECK": "0", "SEMGREP_SEND_METRICS": "off", "TRIVY_DISABLE_TELEMETRY": "true", "TRIVY_SKIP_VERSION_CHECK": "true", "TRIVY_NO_PROGRESS": "true"})

    async def _run(self, argv: list[str], cwd: Path | None = None, root: Path | None = None, on_output: Callable[[str], None] | None = None, good: tuple[int, ...] = (0,)) -> str:
        limit = self._app.settings.current.security_lab.scan_timeout_s
        result = await self._app.processes.run(argv, cwd=str(cwd) if cwd else None, timeout=limit, env=await asyncio.to_thread(self._env, root), on_output=on_output, limit=20_000_000)
        if result.timed_out:
            raise EngineTimeout(f"It took longer than {limit:.0f} s and was stopped.")
        if result.exit_code not in good:
            lines = [line for line in result.output.strip().splitlines() if line.strip()]
            raise EngineError(f"It ended with code {result.exit_code}: {self._app.secrets.redact(' '.join(lines[-3:]))[:400]}")
        return result.output

    def _safe_files(self, root: Path) -> list[str]:
        """Files of the project, without those the owner protects. Their names are still checked elsewhere."""
        if root.is_file():
            return [root.name]
        return [f for f in list_files(root) if not self._app.path_policy.is_sensitive(f)]

    # -- code ---------------------------------------------------------------------------------
    async def builtin(self, root: Path, kinds: set[str], note: Callable[[str], None]) -> list[Finding]:
        base = root.parent if root.is_file() else root

        def work() -> list[Finding]:
            out: list[Finding] = []
            for name in self._safe_files(root):
                path = base / name
                try:
                    if (not language_of(name) and not re.search(r"\.(?:plist|pem|ejs|hbs|jinja2|j2|erb|tfvars)$", name)) or path.stat().st_size > MAX_FILE:
                        continue
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                out += [f for f in scan_text(name, text) if (f.category == "secret" and "secrets" in kinds) or (f.category == "code" and "code" in kinds) or (f.category in ("config", "container") and "config" in kinds)]
            out += self._committed_secrets(root) if "secrets" in kinds and root.is_dir() else []
            return out

        return await asyncio.to_thread(work)

    def _committed_secrets(self, root: Path) -> list[Finding]:
        """Key and .env files that git tracks. They are reported by name; their content is never opened."""
        out = []
        for name in (git_files(root) or []) if (root / ".git").exists() else []:
            if self._app.path_policy.is_sensitive(name) and not re.search(r"(?i)\.(?:example|sample|template|dist)$", name):
                out.append(Finding("secret-file-in-git", "Protected file is part of the Git repository", "high", "high", "secret", name, 0, f"{name} is tracked by Git", "Run 'git rm --cached' for it, add it to .gitignore, and replace the keys in it: they stay in the history.", CWE.format(538)))
            elif re.search(r"(?i)\.(?:pyc|class|db|sqlite3?|pkl|jar|dll|exe)$", name):
                out += self._keys_in_binary(root, name)
        return out

    @staticmethod
    def _keys_in_binary(root: Path, name: str) -> list[Finding]:
        """Compiled files keep the texts of the program, keys included, even when the source file was left out."""
        path = root / name
        try:
            if path.stat().st_size > 20_000_000:
                return []
            text = path.read_bytes().decode("latin-1")
        except OSError:
            return []
        return [Finding(f"secret-{rule}-compiled", f"{title} inside a compiled file", "critical", "high", "secret", name, 0, f"{mask(match[1])} in {name}", "Replace this key at its provider now: anyone who has the file can read it. Then remove compiled files from Git and add them to .gitignore.", CWE.format(798)) for rule, title, pattern in SECRETS if rule != "connection-string" and (match := re.search(pattern.pattern.replace(r"\b", ""), text))]  # the byte before a text is its length, which can look like a letter

    async def semgrep(self, root: Path, kinds: set[str], note: Callable[[str], None]) -> list[Finding]:
        configs = ["--config", str(data_file("semgrep.yml"))]
        if self._app.settings.current.security_lab.online_rules:
            configs += ["--config", "p/default"]
        with tempfile.TemporaryDirectory(prefix="jarvis-scan-") as tmp:
            report = Path(tmp) / "report.json"
            # Exit code 1 only says that something was found.
            await self._run([self.program("semgrep") or "semgrep", "scan", "--metrics=off", "--disable-version-check", "--json", f"--output={report}", "--quiet", "--timeout=20", "--max-target-bytes=1500000", *configs, str(root)], root=root, good=(0, 1))
            data = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
        if not data.get("results") and any(e.get("level") == "error" and not e.get("path") for e in data.get("errors", [])):
            raise EngineError(str(data["errors"][0].get("message") or data["errors"][0].get("long_msg") or "Semgrep reported an error.")[:300])
        base = root.parent if root.is_file() else root
        cache: dict[str, list[str]] = {}
        out = []
        for r in data.get("results", []):
            path = Path(r["path"]) if os.path.isabs(r["path"]) else base / r["path"]
            name = os.path.relpath(path, base).replace("\\", "/")
            if self._app.path_policy.is_sensitive(name):
                continue
            meta = r["extra"].get("metadata") or {}
            start, end = r["start"]["line"], r["end"]["line"]
            lines = cache.setdefault(name, path.read_text(encoding="utf-8", errors="replace").split("\n") if path.is_file() else [])
            evidence = " ".join(line.strip() for line in lines[start - 1 : min(end, start + 3)])
            level = str(meta.get("severity") or {"ERROR": "high", "WARNING": "medium", "INFO": "low"}.get(r["extra"].get("severity", ""), "medium")).lower()
            cwe = meta.get("cwe")
            cwe = cwe[0] if isinstance(cwe, list) and cwe else cwe
            number = re.search(r"\d+", str(cwe or ""))
            rule = r["check_id"].rsplit(".", 1)[-1]
            out.append(Finding(
                rule, str(meta.get("title") or rule.replace("-", " ").capitalize()), level if level in SEVERITIES else "medium", str(meta.get("confidence", "medium")).lower(), "secret" if "secret" in rule else "code",
                name, start, evidence[:300], str(meta.get("fix") or r["extra"].get("message", ""))[:800], CWE.format(number[0]) if number else str(meta.get("source", "")), "semgrep",
            ))  # fmt: skip
        return out

    async def gitleaks(self, root: Path, kinds: set[str], note: Callable[[str], None]) -> list[Finding]:
        exe = self.program("gitleaks") or "gitleaks"
        out: list[Finding] = []
        with tempfile.TemporaryDirectory(prefix="jarvis-scan-") as tmp:
            modes = ["dir", *(["git"] if (root / ".git").exists() else [])]
            for mode in modes:
                report = Path(tmp) / f"{mode}.json"
                await self._run([exe, mode, str(root), "--report-format", "json", "--report-path", str(report), "--redact", "--exit-code", "0", "--no-banner"], root=root)
                for r in json.loads(report.read_text(encoding="utf-8") or "[]") if report.exists() else []:
                    name = os.path.relpath(r["File"], root).replace("\\", "/") if os.path.isabs(r["File"]) else r["File"].replace("\\", "/")
                    commit = r.get("Commit", "")
                    if commit and any(f.file == name and f.rule == f"secret-{r['RuleID']}" for f in out):
                        continue  # still in the file, already listed
                    title = r.get("Description") or r["RuleID"]
                    out.append(Finding(
                        f"secret-{r['RuleID']}" + ("-history" if commit else ""), f"{title.split(',')[0][:120]}" + (" (in the Git history)" if commit else ""), "high", "high", "secret", name, r.get("StartLine", 0),
                        str(r.get("Match", ""))[:200] + (f" - commit {commit[:8]}" if commit else ""), "Replace the key at its provider now. Deleting the line is not enough: the history keeps it.", CWE.format(798), "gitleaks",
                    ))  # fmt: skip
        return out

    # -- dependencies -------------------------------------------------------------------------
    async def osv_scanner(self, root: Path, kinds: set[str], note: Callable[[str], None]) -> list[Finding]:
        out: list[Finding] = []
        with tempfile.TemporaryDirectory(prefix="jarvis-scan-") as tmp:
            report = Path(tmp) / "report.json"
            # 1: something was found. 128: no packages in this folder.
            await self._run([self.program("osv-scanner") or "osv-scanner", "scan", "source", "-r", "--format", "json", "--output-file", str(report), str(root)], root=root, good=(0, 1, 128))
            data = json.loads(report.read_text(encoding="utf-8") or "{}") if report.exists() else {}
        for result in data.get("results") or []:
            source = result["source"]["path"]
            name = os.path.relpath(source, root).replace("\\", "/") if os.path.isabs(source) else source
            for entry in result.get("packages") or []:
                p = entry["package"]
                package = Package(p.get("ecosystem", ""), p["name"], p["version"], name)
                by_id = {v["id"]: v for v in entry.get("vulnerabilities") or []}
                for group in entry.get("groups") or [{"ids": [i]} for i in by_id]:
                    known = [by_id[i] for i in group["ids"] if i in by_id]
                    if known:
                        out.append(self._vulnerable(package, known, "osv-scanner"))
        return out

    async def osv(self, root: Path, kinds: set[str], note: Callable[[str], None]) -> list[Finding]:
        """The same database, asked directly, for computers without OSV-Scanner."""
        packages, files = await asyncio.to_thread(packages_of, root)
        if not packages:
            raise EngineError("No lock file with exact versions was found (package-lock.json, poetry.lock, requirements.txt with ==, pom.xml, go.mod and others).")
        note(f"Looking up {len(packages)} packages from {', '.join(files[:4])}\n")
        base = self._app.settings.current.security_lab.osv_url.rstrip("/")
        found: dict[Package, list[str]] = {}
        async with guarded_client(self._app.settings.current.server.port, allow_private=lambda host: host in base, timeout=30) as http:
            try:
                for start in range(0, len(packages), 500):
                    pending = [(p, {"package": {"name": p.name, "ecosystem": p.ecosystem}, "version": p.version}) for p in packages[start : start + 500]]
                    while pending:
                        reply = await http.post(f"{base}/v1/querybatch", json={"queries": [q for _, q in pending]})
                        if reply.status_code != 200:
                            raise EngineError(f"osv.dev answered with status {reply.status_code}: {reply.text[:200]}")
                        following = []
                        for (package, query), result in zip(pending, reply.json()["results"], strict=False):
                            found.setdefault(package, []).extend(v["id"] for v in (result or {}).get("vulns") or [])
                            if token := (result or {}).get("next_page_token"):
                                following.append((package, {**query, "page_token": token}))
                        pending = following
                ids = list(dict.fromkeys(i for v in found.values() for i in v))
                note(f"{len(ids)} advisories apply; reading them\n")
                gate, details = asyncio.Semaphore(12), {}

                async def detail(vuln_id: str) -> None:
                    async with gate:
                        answer = await http.get(f"{base}/v1/vulns/{vuln_id}")
                        if answer.status_code == 200:
                            details[vuln_id] = answer.json()

                await asyncio.gather(*(detail(i) for i in ids[:600]))
            except httpx.HTTPError as exc:
                raise EngineError(f"osv.dev could not be reached ({type(exc).__name__}). Dependencies were not checked.") from exc
        out: list[Finding] = []
        for package, vulns in found.items():
            groups: list[list[dict[str, Any]]] = []
            for vuln in (details.get(i, {"id": i}) for i in vulns):
                if vuln.get("withdrawn"):
                    continue
                names = {vuln["id"], *vuln.get("aliases", [])}
                same = next((g for g in groups if any(names & {v["id"], *v.get("aliases", [])} for v in g)), None)
                same.append(vuln) if same else groups.append([vuln])
            out += [self._vulnerable(package, g, "osv") for g in groups]
        return out

    @staticmethod
    def _vulnerable(package: Package, records: list[dict[str, Any]], engine: str) -> Finding:
        """One finding for one flaw, whatever number of databases list it."""
        rated = [severity_of(v) for v in records]
        severity, basis = min(rated, key=lambda r: (r[1] == "not rated", SEVERITIES.index(r[0])))
        main = next((v for v in records if v["id"].startswith("GHSA")), records[0])
        names = sorted({n for v in records for n in (v["id"], *v.get("aliases", []))}, key=lambda n: (not n.startswith("CVE"), n))
        fixed = next_fix(package.version, sorted({f for v in records for f in fixed_versions(v, package)}, key=lambda f: [int(x) if x.isdigit() else -1 for x in re.split(r"[.+-]", f)]))
        summary = main.get("summary") or (main.get("details") or "").strip().split("\n")[0][:160] or "Known vulnerability"
        return Finding(
            names[0], f"{package.name} {package.version}: {summary}"[:300], severity, "high", "dependency", package.file, package.line, f"{', '.join(names[:4])} ({basis})",
            f"Update {package.name} to {fixed} or later, then run the tests." if fixed else "No fixed version is listed. Read the advisory; consider replacing the package.", f"https://osv.dev/vulnerability/{main['id']}", engine,
        )  # fmt: skip

    async def trivy(self, target: Path | str, kinds: set[str], note: Callable[[str], None]) -> list[Finding]:
        exe = self.program("trivy") or "trivy"
        image = isinstance(target, str)
        scanners = [s for s, on in (("vuln", "dependencies" in kinds or image), ("misconfig", "config" in kinds)) if on]
        with tempfile.TemporaryDirectory(prefix="jarvis-scan-") as tmp:
            report = Path(tmp) / "report.json"
            await self._run([exe, "image" if image else "fs", "--format", "json", "--output", str(report), "--quiet", "--scanners", ",".join(scanners), str(target)], root=None if image else Path(target))
            data = json.loads(report.read_text(encoding="utf-8") or "{}") if report.exists() else {}
        out: list[Finding] = []
        for result in data.get("Results") or []:
            name = result.get("Target", "")
            for v in result.get("Vulnerabilities") or []:
                fixed = v.get("FixedVersion", "")
                out.append(Finding(
                    v["VulnerabilityID"], f"{v['PkgName']} {v['InstalledVersion']}: {v.get('Title') or 'Known vulnerability'}"[:300], _trivy(v.get("Severity")), "high", "dependency", name, 0, f"{v['VulnerabilityID']} ({v.get('SeveritySource', 'trivy')})",
                    f"Update {v['PkgName']} to {fixed}, then run the tests." if fixed else "No fixed version is available yet.", v.get("PrimaryURL", ""), "trivy",
                ))  # fmt: skip
            for m in result.get("Misconfigurations") or []:
                if m.get("Status", "FAIL") == "FAIL":
                    line = (m.get("CauseMetadata") or {}).get("StartLine", 0)
                    out.append(Finding(m.get("ID") or m.get("AVDID", ""), m.get("Title", "")[:300], _trivy(m.get("Severity")), "high", "container" if "docker" in name.lower() else "config", name, line, m.get("Message", "")[:300], m.get("Resolution", ""), m.get("PrimaryURL", ""), "trivy"))
        return out

    # -- malware ------------------------------------------------------------------------------
    def yara_rules(self) -> tuple[Any, list[str]]:
        """JARVIS's own rules plus every rule file the owner added. A broken file is reported, not hidden."""
        import yara

        sources = {f"jarvis/{p.stem}": p for p in sorted(data_file("yara").glob("*.yar"))}
        broken = []
        for path in sorted(self._app.paths.yara_rules.rglob("*.yar*")):
            try:
                yara.compile(filepath=str(path), includes=False)
                sources[f"own/{path.stem}"] = path
            except yara.Error as exc:
                broken.append(f"{path.name}: {exc}")
        return yara.compile(filepaths={k: str(v) for k, v in sources.items()}, includes=False), broken

    async def yara(self, target: Path, kinds: set[str], note: Callable[[str], None]) -> list[Finding]:
        def work() -> tuple[list[Finding], list[str]]:
            import yara

            rules, problems = self.yara_rules()
            files = [target] if target.is_file() else [p for p in _walk(target) if not self._app.path_policy.is_sensitive(str(p))]
            out: list[Finding] = []
            for path in files:
                try:
                    if path.stat().st_size > 100_000_000:
                        continue
                    matches = rules.match(str(path), timeout=30)
                except (yara.Error, OSError):
                    continue  # locked, or gone in the meantime
                name = path.name if target.is_file() else path.relative_to(target).as_posix()
                for match in matches:
                    meta = match.meta
                    severity = str(meta.get("severity", "medium")).lower()
                    out.append(Finding(match.rule, str(meta.get("title") or meta.get("description") or match.rule)[:200], severity if severity in SEVERITIES else "medium", "medium", "malware", name, 0, f"YARA rule {match.namespace}/{match.rule}", str(meta.get("fix", "Do not open the file. Check it with your antivirus.")), str(meta.get("reference", "")), "yara"))
            return out, problems

        out, problems = await asyncio.to_thread(work)
        if problems:
            note(f"Rule files with errors were left out: {'; '.join(problems)}\n")
        return out

    async def defender(self, target: Path, kinds: set[str], note: Callable[[str], None]) -> list[Finding]:
        exe = defender_path()
        if exe is None:
            raise EngineError("Defender's command line tool was not found.")
        # DisableRemediation: Defender only reports. It does not delete, move or log anything.
        text = await self._run([exe, "-Scan", "-ScanType", "3", "-File", str(target), "-DisableRemediation"], good=(0, 2))
        threats = parse_defender(text, target)
        if not threats and "found no threats" not in text.lower():
            raise EngineError(f"Defender did not finish the scan: {' '.join(text.split())[-300:]}")
        return threats

    # -- running websites and hosts --------------------------------------------------------------
    async def nuclei(self, url: str, kinds: set[str], note: Callable[[str], None]) -> list[Finding]:
        exe = self.program("nuclei") or "nuclei"
        if time.time() - self._app.db.kv_get("nuclei.templates_at", 0) > 7 * 86400:
            note("Nuclei gets its current templates\n")  # it does not do this by itself when update checks are off
            text = await self._run([exe, "-update-templates"])
            if problem := re.search(r"Failed to (?:install|update) nuclei templates: (.+)", text):  # it still ends without an error code
                raise EngineError(f"Nuclei could not download its templates: {problem[1].strip()[:200]}. Try again later.")
            self._app.db.kv_set("nuclei.templates_at", time.time())
        out = Results()
        # All templates together need hours. First known mistakes in the setup, then what fits the technology of the site.
        for what, choice in (("common mistakes", ["-tags", "exposure,misconfig,tech"]), ("known flaws of the detected technology", ["-automatic-scan"])):
            note(f"Nuclei checks for {what}\n")
            with tempfile.TemporaryDirectory(prefix="jarvis-scan-") as tmp:
                report = Path(tmp) / "report.jsonl"
                try:
                    await self._run([exe, "-u", url, *choice, "-jsonl", "-output", str(report), "-silent", "-disable-update-check", "-no-interactsh", "-rate-limit", "40", "-concurrency", "10", "-timeout", "6", "-exclude-tags", "dos,fuzz,fuzzing,intrusive,bruteforce,brute-force,default-login"], on_output=note)
                except EngineTimeout as exc:
                    out.partial = f"{exc} Only a part of the checks for {what} was done."
                out += _nuclei_findings(report.read_text(encoding="utf-8") if report.exists() else "")
        return out

    async def zap(self, url: str, kinds: set[str], note: Callable[[str], None]) -> list[Finding]:
        exe = self.program("zap") or "zap"
        with tempfile.TemporaryDirectory(prefix="jarvis-scan-") as tmp:
            report = Path(tmp) / "report.json"
            await self._run([exe, "-cmd", "-dir", str(Path(tmp) / "home"), "-quickurl", url, "-quickout", str(report)], cwd=Path(exe).parent, on_output=note)
            if not report.exists():
                raise EngineError("ZAP finished without a report. It needs Java 17 or newer.")
            data = json.loads(report.read_text(encoding="utf-8"))
        out = []
        sites = data.get("site") or []
        for site in sites if isinstance(sites, list) else [sites]:
            for a in site.get("alerts") or []:
                spot = next((i.get("uri", "") for i in a.get("instances") or []), site.get("@name", ""))
                out.append(Finding(f"zap-{a.get('pluginid', '')}", a.get("alert") or a.get("name", ""), {"3": "high", "2": "medium", "1": "low"}.get(str(a.get("riskcode")), "info"), {"3": "high", "2": "medium"}.get(str(a.get("confidence")), "low"), "web", spot[:300], 0, _plain(a.get("desc"))[:300], _plain(a.get("solution"))[:600], CWE.format(a["cweid"]) if str(a.get("cweid", "-1")).isdigit() else "", "zap"))
        return out

    async def nmap(self, host: str, ports: list[int], note: Callable[[str], None]) -> list[dict[str, Any]]:
        """Services and versions behind the given ports. Plain connections, no scripts that test for flaws."""
        with tempfile.TemporaryDirectory(prefix="jarvis-scan-") as tmp:
            report = Path(tmp) / "report.xml"
            await self._run([self.program("nmap") or "nmap", "-sT", "-Pn", "-sV", "--version-light", "--open", "--noninteractive", "-T3", "-p", ",".join(map(str, ports)), "-oX", str(report), host])
            root = ET.fromstring(re.sub(r"<!DOCTYPE[^>]*>", "", report.read_text(encoding="utf-8")))  # noqa: S314 - written by nmap just now
        out = []
        for port in root.iter("port"):
            service = port.find("service")
            found = dict(service.attrib) if service is not None else {}
            out.append({"port": int(port.get("portid", 0)), "service": found.get("name", ""), "version": " ".join(x for x in (found.get("product"), found.get("version")) if x)})
        return out


def _nuclei_findings(text: str) -> list[Finding]:
    out: dict[tuple[str, str], Finding] = {}
    for line in text.splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue  # the last line of a run that was stopped
        info = r.get("info") or {}
        severity = str(info.get("severity", "info")).lower()
        refs = info.get("reference") or []
        name = str(info.get("name", r["template-id"])) + (f": {r['matcher-name']}" if r.get("matcher-name") else "")
        place = str(r.get("matched-at") or r.get("host", ""))[:300]
        out.setdefault((r["template-id"] + str(r.get("matcher-name", "")), place), Finding(r["template-id"], name[:300], severity if severity in SEVERITIES else "info", "high", "web", place, 0, " ".join(str(info.get("description", "")).split())[:300], " ".join(str(info.get("remediation", "")).split())[:600], refs[0] if isinstance(refs, list) and refs else str(refs or ""), "nuclei"))
    return list(out.values())


def _plain(html: str | None) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html or "").split())


def _trivy(severity: str | None) -> str:
    low = (severity or "").lower()
    return low if low in SEVERITIES else "info"


def _walk(folder: Path, limit: int = 50_000) -> list[Path]:
    out: list[Path] = []
    for base, dirs, files in walk(folder):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", ".venv", "venv", "__pycache__")]
        out += [Path(base, f) for f in files]
        if len(out) >= limit:
            break
    return out[:limit]


def defender_path() -> str | None:
    """The newest version. Windows keeps updates in a folder of their own."""
    if sys.platform != "win32":
        return None
    platform = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft" / "Windows Defender" / "Platform"
    try:
        versions = sorted((p for p in platform.iterdir() if p.is_dir()), key=lambda p: [int(n) for n in re.findall(r"\d+", p.name)], reverse=True)
    except OSError:
        versions = []
    for folder in [*versions, Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Windows Defender"]:
        if (folder / "MpCmdRun.exe").is_file():
            return str(folder / "MpCmdRun.exe")
    return None


def parse_defender(text: str, target: Path) -> list[Finding]:
    """Reads '<name of the threat>' and the files listed below it."""
    out = []
    for block in re.split(r"-{5,}\s*Threat information\s*-{5,}", text)[1:]:
        name = re.search(r"Threat\s*:\s*(\S.*)", block)
        files = re.findall(r"(?:file|containerfile)\s*:\s*(\S.*)", block)
        for file in files or [str(target)]:
            path = file.strip()
            shown = os.path.relpath(path.split("->")[0], target) if target.is_dir() and path.lower().startswith(str(target).lower()) else os.path.basename(path)
            out.append(Finding("defender", f"Defender recognizes {name[1].strip() if name else 'a threat'}", "critical", "high", "malware", shown.replace("\\", "/"), 0, f"Threat: {name[1].strip() if name else 'unnamed'}", "Do not open it. Let Defender remove it: Windows Security > Virus & threat protection > Scan options > Custom scan.", "", "defender"))
    return out


__all__ = ["EngineError", "EngineTimeout", "Engines", "Results", "defender_path", "mask", "parse_defender"]
