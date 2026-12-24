"""The Cybersecurity Lab: scans, findings with a history, and the scope that active tests must stay in.

Three rules hold everywhere here. A finding exists only because a scanner reported it. An engine that did not run
is named in the result, so a clean report never hides a missing check. A finding becomes "fixed" only when the
engine that reported it ran again and no longer sees it.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import re
import socket
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import psutil

from ..core.db import dumps, new_id
from ..security.levels import PolicyDenied
from ..tools.base import ToolError
from .engines import EngineError, Engines
from .rules import SEVERITIES, Finding

if TYPE_CHECKING:
    from ..runtime import Jarvis

KINDS = ("code", "secrets", "dependencies", "config")
CATEGORIES = {"code": "code", "secrets": "secret", "dependencies": "dependency", "config": "config"}  # containers count as config
STATUSES = ("open", "confirmed", "accepted", "false_positive", "fixed")
STATEMENT = "I own these systems or have written permission to test them."
_CONFIDENCE = ("high", "medium", "low")
_BETTER = ("semgrep", "gitleaks", "osv-scanner", "trivy", "osv", "builtin")


class SecurityLab:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self._db = app.db
        self.engines = Engines(app)
        self._heavy = asyncio.Semaphore(2)  # scanners need much memory and every core they get

    # -- scopes -------------------------------------------------------------------------------
    def grant(self, name: str, targets: list[str], statement: str, hours: float) -> dict[str, Any]:
        """Only the owner gets here, by pressing the button and typing the statement."""
        if " ".join(statement.split()).lower().rstrip(".") != STATEMENT.lower().rstrip("."):
            raise ToolError(f"Type this sentence to confirm: {STATEMENT}")
        cleaned = [check_target(t) for t in targets if t.strip()]
        if not cleaned:
            raise ToolError("Name at least one host, address or network.")
        row = {"id": new_id("scp"), "name": name.strip()[:120] or cleaned[0], "targets": dumps(cleaned), "statement": STATEMENT, "granted_at": time.time(), "expires_at": time.time() + min(max(hours, 0.5), 720) * 3600}
        self._db.insert("scopes", row)
        self._app.audit.log("security", "scope for active testing granted", actor="owner", target=", ".join(cleaned), scope=row["id"], hours=hours)
        self._app.bus.publish("scope.updated", id=row["id"])
        return self._scope(row)

    def revoke(self, scope_id: str) -> None:
        if not self._db.update("scopes", scope_id, revoked_at=time.time()):
            raise ToolError("There is no such scope.")
        self._app.audit.log("security", "scope for active testing revoked", actor="owner", target=scope_id)
        self._app.bus.publish("scope.updated", id=scope_id)

    @staticmethod
    def _scope(row: dict[str, Any]) -> dict[str, Any]:
        targets = row["targets"]
        return {**row, "targets": json.loads(targets) if isinstance(targets, str) else targets, "active": not row.get("revoked_at") and row["expires_at"] > time.time()}

    def scopes(self) -> list[dict[str, Any]]:
        return [self._scope(r) for r in self._db.query("SELECT * FROM scopes ORDER BY granted_at DESC LIMIT 100")]

    def scope_for(self, host: str, addresses: list[str]) -> dict[str, Any] | None:
        return next((s for s in self.scopes() if s["active"] and any(covers(t, host, addresses) for t in s["targets"])), None)

    async def addresses(self, host: str) -> list[str]:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ToolError(f"{host} could not be found.") from exc
        return sorted({i[4][0] for i in infos})

    async def require_scope(self, host: str) -> list[str]:
        """The addresses of the host, if it may be tested actively. This computer always may."""
        addresses = await self.addresses(host)
        if is_this_computer(addresses):
            return addresses
        if not self._app.settings.current.security_lab.active_testing:
            raise PolicyDenied(f"Active testing of other systems is switched off. {host} is not this computer. You can switch it on and add a scope in the Cybersecurity Lab.")
        if self.scope_for(host, addresses) is None:
            raise PolicyDenied(f"{host} is in no active scope. Add it in the Cybersecurity Lab, only if you own it or have written permission.")
        return addresses

    # -- scanning a project ---------------------------------------------------------------------
    def plan(self, kinds: set[str]) -> tuple[list[str], dict[str, str]]:
        """(engines that will run, engine -> why it will not)."""
        chosen, missing = [], {}
        for engine, wants in (("builtin", {"code", "secrets", "config"}), ("semgrep", {"code"}), ("gitleaks", {"secrets"}), ("osv-scanner", {"dependencies"}), ("trivy", {"dependencies", "config"})):
            if not wants & kinds:
                continue
            ok, why = self.engines.available(engine)
            chosen.append(engine) if ok else missing.update({engine: why})
        if "dependencies" in kinds and "osv-scanner" not in chosen:
            ok, why = self.engines.available("osv")  # the same database, asked directly
            chosen.append("osv") if ok else missing.update({"osv": why})
        return chosen, missing

    async def scan(self, root: Path, kinds: set[str], *, project_id: str | None = None, within: str = "", note: Callable[[str], None] = lambda _t: None) -> dict[str, Any]:
        """Checks a project, or one file or folder of it (`within`, relative to the root)."""
        target = root / within if within else root
        chosen, missing = self.plan(kinds)
        # Engines name files relative to what they were given; findings always name them relative to the project.
        prefix = within if target.is_dir() else within.rpartition("/")[0]

        async def start(engine: str) -> list[Finding]:
            found = await self._engine(engine, target, kinds, note)
            for f in found if prefix else []:
                f.file = f"{prefix}/{f.file}"
            return found

        return await self._scan("project", str(target), chosen, missing, start, root=root, project_id=project_id, kinds=kinds, within=within, note=note)

    async def scan_image(self, image: str, note: Callable[[str], None] = lambda _t: None) -> dict[str, Any]:
        ok, why = self.engines.available("trivy")
        if not ok:
            raise ToolError(f"Container images are checked with Trivy. {why}")
        return await self._scan("image", image, ["trivy"], {}, lambda _e: self.engines.trivy(image, {"dependencies"}, note), kinds={"dependencies"}, note=note)

    def _engine(self, engine: str, target: Path, kinds: set[str], note: Callable[[str], None]) -> Any:
        run = {"builtin": self.engines.builtin, "semgrep": self.engines.semgrep, "gitleaks": self.engines.gitleaks, "osv-scanner": self.engines.osv_scanner, "osv": self.engines.osv, "trivy": self.engines.trivy}[engine]
        return run(target, kinds, note)

    async def _scan(self, kind: str, target: str, chosen: list[str], missing: dict[str, str], start: Callable[[str], Any], *, root: Path | None = None, project_id: str | None = None, kinds: set[str] = frozenset(), within: str = "", note: Callable[[str], None] = lambda _t: None) -> dict[str, Any]:  # type: ignore[assignment]
        app, scan_id, began = self._app, new_id("scn"), time.time()
        report: dict[str, dict[str, Any]] = {e: {"status": "missing", "reason": why} for e, why in missing.items()}
        report.update({e: {"status": "running"} for e in chosen})
        self._db.insert("scans", {"id": scan_id, "kind": kind, "target": target, "project_id": project_id, "status": "running", "engines": dumps(report), "summary": "{}", "started_at": began})
        app.bus.publish("scan.started", id=scan_id, kind=kind, target=target, project_id=project_id, engines=report)
        found: list[Finding] = []

        async def one(engine: str) -> None:
            async with self._heavy:
                started = time.perf_counter()
                app.bus.publish("scan.progress", id=scan_id, engine=engine, status="running")
                try:
                    results = await start(engine)
                    partial = getattr(results, "partial", "")
                    report[engine] = {"status": "partial" if partial else "ok", "count": len(results), "ms": round((time.perf_counter() - started) * 1000), **({"reason": partial} if partial else {})}
                    found.extend(results)
                    note(f"{self.engines.info[engine]['name']}: {len(results)} found\n")
                except (EngineError, OSError, ValueError, KeyError, TypeError) as exc:
                    reason = str(exc) if isinstance(exc, EngineError) else f"Its report could not be read ({type(exc).__name__}: {exc})."
                    report[engine] = {"status": "failed", "reason": app.secrets.redact(reason)[:500]}
                    note(f"{self.engines.info[engine]['name']} did not finish: {report[engine]['reason']}\n")
                app.bus.publish("scan.progress", id=scan_id, engine=engine, **report[engine])

        try:
            await asyncio.gather(*(one(e) for e in chosen))
        except asyncio.CancelledError:
            self._db.update("scans", scan_id, status="cancelled", engines=dumps(report), finished_at=time.time())
            app.bus.publish("scan.finished", id=scan_id, status="cancelled")
            raise
        ok = {e for e, r in report.items() if r["status"] == "ok"}
        rows, fixed = await asyncio.to_thread(self._record, scan_id, merge(found), ok, root, project_id or target if kind != "project" else project_id, project_id, kinds, within)
        counts = {s: sum(r["severity"] == s and r["status"] in ("open", "confirmed") for r in rows) for s in SEVERITIES}
        status = "done" if ok or any(r["status"] == "partial" for r in report.values()) else "failed"
        summary = {"counts": counts, "new": sum(r["new"] for r in rows), "fixed": len(fixed), "ignored": sum(r["status"] in ("accepted", "false_positive") for r in rows)}
        self._db.update("scans", scan_id, status=status, engines=dumps(report), summary=dumps(summary), finished_at=time.time())
        app.metrics.record("scan.ms", (time.time() - began) * 1000, kind=kind)
        app.bus.publish("scan.finished", id=scan_id, status=status, project_id=project_id, summary=summary, engines=report)
        return {"id": scan_id, "status": status, "engines": report, "summary": summary, "findings": rows, "fixed": fixed}

    # -- findings -----------------------------------------------------------------------------
    def _record(self, scan_id: str, found: list[Finding], ok: set[str], root: Path | None, owner: str | None, project_id: str | None, kinds: set[str], within: str) -> tuple[list[dict[str, Any]], list[str]]:
        now, rows, seen = time.time(), [], {}
        lines: dict[str, list[str]] = {}
        with self._db.tx() as conn:
            for f in sorted(found, key=lambda f: (SEVERITIES.index(f.severity), _CONFIDENCE.index(f.confidence) if f.confidence in _CONFIDENCE else 1, f.file, f.line))[:3000]:
                text = f.evidence
                if root is not None and f.line and f.category in ("code", "secret", "config", "container") and "commit " not in f.evidence:
                    base = root if root.is_dir() else root.parent
                    if f.file not in lines:
                        path = base / f.file
                        lines[f.file] = path.read_text(encoding="utf-8", errors="replace").split("\n") if path.is_file() and path.stat().st_size < 3_000_000 else []
                    # The line's own text, so a finding keeps its history when code above it moves.
                    text = lines[f.file][f.line - 1] if 0 < f.line <= len(lines[f.file]) else text
                key = "|".join((str(owner), f.category, f.reference if f.category in ("code", "secret") and f.reference else f.rule, f.file, "".join(text.split())))
                seen[key] = seen.get(key, 0) + 1
                print_ = hashlib.sha256(f"{key}|{seen[key]}".encode()).hexdigest()
                old = conn.execute("SELECT id, status, first_seen, note FROM findings WHERE fingerprint=?", (print_,)).fetchone()
                fields = {
                    "scan_id": scan_id, "project_id": project_id, "engine": f.engine, "rule": f.rule, "severity": f.severity, "confidence": f.confidence, "category": f.category, "title": f.title, "file": f.file, "line": f.line,
                    "evidence": self._app.secrets.redact(f.evidence)[:1000], "remediation": f.remediation[:1500], "reference": f.reference[:500], "last_seen": now,
                }  # fmt: skip
                if old:
                    fields["status"] = "open" if old["status"] == "fixed" else old["status"]  # it came back
                    conn.execute(f"UPDATE findings SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", (*fields.values(), old["id"]))
                    rows.append({"id": old["id"], **fields, "note": old["note"], "first_seen": old["first_seen"], "new": False})
                else:
                    row = {"id": new_id("fnd"), **fields, "fingerprint": print_, "status": "open", "first_seen": now, "note": ""}
                    conn.execute(f"INSERT INTO findings({', '.join(row)}) VALUES({', '.join('?' for _ in row)})", tuple(row.values()))
                    rows.append({**row, "new": True})
            fixed = self._settle(conn, {r["id"] for r in rows}, ok, project_id, kinds, within, now) if project_id else []
        return rows, fixed

    @staticmethod
    def _settle(conn: Any, seen: set[str], ok: set[str], project_id: str, kinds: set[str], within: str, now: float) -> list[str]:
        """Findings that an engine reported before and does not report any more are fixed."""
        categories = {CATEGORIES[k] for k in kinds if k in CATEGORIES} | ({"container"} if "config" in kinds else set())
        fixed = []
        for row in conn.execute("SELECT id, engine, category, file FROM findings WHERE project_id=? AND status IN ('open','confirmed')", (project_id,)).fetchall():
            inside = not within or row["file"] == within or row["file"].startswith(within.rstrip("/") + "/")
            if row["id"] not in seen and row["category"] in categories and inside and set(row["engine"].split(", ")) <= ok:
                conn.execute("UPDATE findings SET status='fixed', last_seen=? WHERE id=?", (now, row["id"]))
                fixed.append(row["id"])
        return fixed

    def finding(self, finding_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM findings WHERE id=?", (finding_id,))
        if row is None:
            raise ToolError(f"There is no finding {finding_id}.")
        return row

    def findings(self, project_id: str | None = None, *, status: str = "active", severity: str = "", category: str = "", limit: int = 200) -> list[dict[str, Any]]:
        where, params = ["1"], []
        if project_id:
            where.append("project_id=?")
            params.append(project_id)
        if status == "active":
            where.append("status IN ('open','confirmed')")
        elif status != "all":
            where.append("status=?")
            params.append(status)
        if severity:
            where.append(f"severity IN ({','.join('?' for _ in SEVERITIES[: SEVERITIES.index(severity) + 1])})")
            params += SEVERITIES[: SEVERITIES.index(severity) + 1]
        if category:
            where.append("category=?")
            params.append(category)
        order = " ".join(f"WHEN '{s}' THEN {i}" for i, s in enumerate(SEVERITIES))
        return self._db.query(f"SELECT * FROM findings WHERE {' AND '.join(where)} ORDER BY CASE severity {order} END, status='confirmed' DESC, last_seen DESC LIMIT ?", (*params, limit))

    def judge(self, finding_id: str, status: str, note: str) -> dict[str, Any]:
        if status == "fixed":
            raise ToolError("A finding counts as fixed only after a new scan no longer sees it. Run code_scan with this finding.")
        if status in ("accepted", "false_positive") and len(note.strip()) < 5:
            raise ToolError("Say why in the note, so the decision can be understood later.")
        self.finding(finding_id)
        self._db.update("findings", finding_id, status=status, note=note.strip()[:2000])
        self._app.bus.publish("finding.updated", id=finding_id, status=status)
        return self.finding(finding_id)

    def counts(self, project_id: str | None = None) -> dict[str, int]:
        rows = self._db.query("SELECT severity, count(*) n FROM findings WHERE status IN ('open','confirmed')" + (" AND project_id=?" if project_id else "") + " GROUP BY severity", (project_id,) if project_id else ())
        found = {r["severity"]: r["n"] for r in rows}
        return {s: found.get(s, 0) for s in SEVERITIES}

    def scans(self, limit: int = 30) -> list[dict[str, Any]]:
        out = []
        for row in self._db.query("SELECT * FROM scans ORDER BY started_at DESC LIMIT ?", (limit,)):
            out.append({**row, "engines": json.loads(row["engines"] or "{}"), "summary": json.loads(row["summary"] or "{}")})
        return out

    def add_findings(self, kind: str, target: str, found: list[Finding], engines: dict[str, dict[str, Any]], began: float) -> dict[str, Any]:
        """Results of checks that are not about a project: websites, ports, malware, events."""
        scan_id = new_id("scn")
        self._db.insert("scans", {"id": scan_id, "kind": kind, "target": target[:500], "project_id": None, "status": "done", "engines": dumps(engines), "summary": "{}", "started_at": began})
        rows, _ = self._record(scan_id, merge(found), set(), None, f"{kind}:{target}", None, set(), "")
        counts = {s: sum(r["severity"] == s and r["status"] in ("open", "confirmed") for r in rows) for s in SEVERITIES}
        self._db.update("scans", scan_id, summary=dumps({"counts": counts, "new": sum(r["new"] for r in rows)}), finished_at=time.time())
        self._app.bus.publish("scan.finished", id=scan_id, status="done", kind=kind, target=target, summary={"counts": counts}, engines=engines)
        return {"id": scan_id, "findings": rows, "counts": counts}

    def report(self, project_id: str | None = None) -> str:
        """The findings as Markdown, to keep or to hand on."""
        rows = self.findings(project_id, status="all", limit=2000)
        name = self._db.scalar("SELECT name FROM projects WHERE id=?", (project_id,)) if project_id else "all projects"
        lines = [f"# Security report: {name}", "", time.strftime("Created %Y-%m-%d %H:%M by JARVIS. Findings come from scanners; the status shows what was checked by hand."), ""]
        last = next((s for s in self.scans(200) if s["project_id"] == project_id and s["status"] == "done"), None)
        if last:
            lines.append("| Engine | Last scan |\n|---|---|")
            lines += [f"| {self.engines.info[e]['name']} | {r['status']}{': ' + r['reason'] if r.get('reason') else ''} |" for e, r in last["engines"].items()]
            lines.append("")
        for status, title in (("confirmed", "Confirmed"), ("open", "Not yet checked by hand"), ("accepted", "Accepted risks"), ("false_positive", "False alarms"), ("fixed", "Fixed")):
            part = [r for r in rows if r["status"] == status]
            if part:
                lines += [f"## {title} ({len(part)})", ""]
                for r in part:
                    place = f"`{r['file']}{':' + str(r['line']) if r['line'] else ''}`"
                    lines += [f"### {r['severity'].capitalize()}: {r['title']}", "", f"- Where: {place}", f"- Found by: {r['engine']} ({r['rule']}, confidence {r['confidence']})", f"- Evidence: `{r['evidence'].replace('`', chr(39))[:300]}`", f"- Fix: {r['remediation']}", *([f"- Reference: {r['reference']}"] if r["reference"] else []), *([f"- Note: {r['note']}"] if r["note"] else []), ""]
        return "\n".join(lines)


def merge(found: list[Finding]) -> list[Finding]:
    """One entry when several engines report the same problem on the same line, or the same flaw in a package."""
    groups: dict[tuple, list[Finding]] = {}
    for f in found:
        if f.category == "dependency":
            key: tuple = (f.category, f.file, f.rule, f.title.split(":", 1)[0].lower())
        elif f.line and f.reference and f.category in ("code", "secret"):
            key = (f.category, f.file, f.line, f.reference)
        else:
            key = (f.category, f.file, f.line, f.rule, f.evidence)
        groups.setdefault(key, []).append(f)
    out = []
    for group in groups.values():
        names = {f.engine for f in group}
        best = min(group, key=lambda f: (_CONFIDENCE.index(f.confidence) if f.confidence in _CONFIDENCE else 1, _BETTER.index(f.engine) if f.engine in _BETTER else 9))
        best.severity = min((f.severity for f in group), key=SEVERITIES.index)
        best.engine = ", ".join(sorted(names))
        out.append(best)
    return out


# -- targets of active tests ---------------------------------------------------------------------


def check_target(raw: str) -> str:
    """A host name, '*.example.com', an address, or a network of at most 256 addresses."""
    text = raw.strip().lower()
    if "://" in text:
        text = urlsplit(text).hostname or ""
    text = text.rstrip(".")
    try:
        network = ipaddress.ip_network(text, strict=False)
    except ValueError:
        if not re.fullmatch(r"(?:\*\.)?(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?\.)*[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?", text) or (text.startswith("*.") and text.count(".") < 2):
            raise ToolError(f"'{raw[:80]}' is not a host name, address or network.") from None
        return text
    if network.num_addresses > 256:
        raise ToolError(f"{raw} covers {network.num_addresses} addresses. A scope may cover at most 256 per entry.")
    return str(network.network_address) if network.num_addresses == 1 else str(network)


def covers(target: str, host: str, addresses: list[str]) -> bool:
    host = host.lower().rstrip(".")
    if target == host:
        return True
    if target.startswith("*."):
        return host.endswith(target[1:])
    try:
        network = ipaddress.ip_network(target)
    except ValueError:
        return False
    # Every address has to be inside. A name that also points elsewhere is not covered by the network.
    return bool(addresses) and all(ipaddress.ip_address(a.split("%")[0]) in network for a in addresses)


def own_addresses() -> set[str]:
    return {a.address.split("%")[0] for entries in psutil.net_if_addrs().values() for a in entries if a.family in (socket.AF_INET, socket.AF_INET6)} | {"127.0.0.1", "::1"}


def is_this_computer(addresses: list[str]) -> bool:
    mine = own_addresses()
    return bool(addresses) and all(ipaddress.ip_address(a.split("%")[0]).is_loopback or a.split("%")[0] in mine for a in addresses)
