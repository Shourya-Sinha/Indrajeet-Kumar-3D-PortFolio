"""Security tools: scan projects, websites, ports, files and this computer, and keep track of findings.

Reading is the default. Anything that sends test traffic to another system needs a scope the owner created.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit

from pydantic import Field

from ..seclab import events as ev
from ..seclab import network as net
from ..seclab.engines import EngineError
from ..seclab.rules import SEVERITIES, Finding
from ..seclab.service import KINDS, is_this_computer
from ..security.levels import EGRESS, Assessment, Level, PolicyDenied
from ..security.urls import is_public_ip, origin_of
from .base import NoParams, Params, Tool, ToolContext, ToolError, ToolResult

if TYPE_CHECKING:
    from ..runtime import Jarvis


class ScanParams(Params):
    kinds: list[Literal["code", "secrets", "dependencies", "config"]] = Field(default_factory=list, description="Empty means all")
    path: str = Field("", description="Only this file or folder of the project", max_length=400)
    image: str = Field("", description="A container image instead of the project", max_length=200, pattern=r"^$|^[\w][\w./:@-]*$")
    finding: str = Field("", description="Check whether this finding is fixed now", max_length=40)


class ListParams(Params):
    status: Literal["active", "open", "confirmed", "accepted", "false_positive", "fixed", "all"] = "active"
    severity: Literal["", "critical", "high", "medium", "low"] = Field("", description="At least this serious")
    limit: int = Field(25, ge=1, le=100)


class UpdateParams(Params):
    finding: str = Field(max_length=40)
    status: Literal["open", "confirmed", "accepted", "false_positive"]
    note: str = Field("", description="Why, from the code you read", max_length=2000)


class WebParams(Params):
    url: str = Field(max_length=500)
    deep: bool = Field(False, description="Also run active test programs. Only inside an authorized scope")


class PortParams(Params):
    host: str = Field("", description="Empty means this computer", max_length=253)
    ports: str = Field("", description="Such as 22,80,8000-8100. Empty means the common ones", max_length=400)
    versions: bool = Field(False, description="Identify services with Nmap")


class MalwareParams(Params):
    path: str = Field(description="File or folder", max_length=400)


class EventParams(Params):
    hours: float = Field(24, ge=1, le=720)


class ScopeParams(Params):
    name: str = Field("", max_length=120)
    targets: list[str] = Field(min_length=1, max_length=20)
    statement: str = Field(max_length=300)
    hours: float = Field(24, ge=0.5, le=720)


class ScopeIdParams(Params):
    scope: str = Field(max_length=40)


def _private(name: str) -> str:
    return f"the code of {name}"


def show(f: dict[str, Any]) -> str:
    place = f"{f['file']}{':' + str(f['line']) if f['line'] else ''}"
    mark = {"confirmed": " [confirmed]", "accepted": " [accepted]", "false_positive": " [false alarm]", "fixed": " [fixed]"}.get(f["status"], "")
    return f"{f['id']} {f['severity']} ({f['confidence']} confidence, {f['engine']}){mark}: {f['title']}\n  at {place}: {f['evidence'][:200]}\n  fix: {f['remediation'][:200]}"


def _count(counts: dict[str, int]) -> str:
    return ", ".join(f"{n} {s}" for s, n in counts.items() if n)


def _engines(ctx: ToolContext, report: dict[str, dict[str, Any]]) -> tuple[str, str]:
    names = ctx.app.security.engines.info
    ran = ", ".join(names[e]["name"] for e, r in report.items() if r["status"] == "ok") or "none"
    gaps = "\n".join(f"- {names[e]['name']} ({names[e]['finds'].lower()}): {r.get('reason', r['status'])}" for e, r in report.items() if r["status"] != "ok")
    return ran, gaps


# -- projects -------------------------------------------------------------------------------------


def _scan_target(p: ScanParams, ctx: ToolContext) -> tuple[dict[str, Any], Path, str, set[str]]:
    app = ctx.app
    project = app.projects.current()
    root = Path(project["path"])
    kinds, within = set(p.kinds or KINDS), p.path.strip()
    if p.finding:
        found = app.security.finding(p.finding)
        if found["project_id"] != project["id"]:
            raise ToolError("This finding belongs to another project. Open that project first.")
        kinds = {{"secret": "secrets", "dependency": "dependencies", "container": "config"}.get(found["category"], found["category"])}
        within = "" if found["category"] == "dependency" or "history" in found["rule"] else found["file"]
        if within and not (root / within).exists():
            within = ""
    if within:
        within = app.path_policy.check(within, base=root).relative_to(root).as_posix()
        within = "" if within == "." else within
    return project, root, within, kinds


def _assess_scan(p: ScanParams, ctx: ToolContext) -> Assessment:
    if p.image:
        return Assessment(Level.NORMAL, f"Scan the container image {p.image}", p.image, effects=frozenset({EGRESS}), origin=f"registry of {p.image.split(':')[0]}")
    project, root, within, kinds = _scan_target(p, ctx)
    return Assessment(Level.READ, f"Scan {project['name']} for security problems", str(root / within), detail={"checks": sorted(kinds)})


async def code_scan(p: ScanParams, ctx: ToolContext) -> ToolResult:
    lab = ctx.app.security
    if p.image:
        result = await lab.scan_image(p.image, ctx.output)
        name, private = p.image, ""
    else:
        project, root, within, kinds = _scan_target(p, ctx)
        result = await lab.scan(root, kinds, project_id=project["id"], within=within, note=ctx.output)
        name, private = project["name"], _private(project["name"])
    counts, ran_gaps = result["summary"]["counts"], _engines(ctx, result["engines"])
    ran, gaps = ran_gaps
    if result["status"] == "failed":
        return ToolResult(f"The scan of {name} did not work: no scanner finished", f"No scanner finished.\n{gaps}", {"scan": result["id"], "engines": result["engines"]}, ok=False)
    if p.finding:
        now = lab.finding(p.finding)
        text = "is fixed: the scanner no longer reports it" if now["status"] == "fixed" else "is still there"
        if now["status"] != "fixed" and p.finding not in {f["id"] for f in result["findings"]}:
            text = f"could not be checked again, because {now['engine']} did not run"
        return ToolResult(f"'{now['title']}' {text}", f"{show(now)}\nThis finding {text}.", {"scan": result["id"], "finding": p.finding, "status": now["status"]}, private=private)
    active = [f for f in result["findings"] if f["status"] in ("open", "confirmed")]
    total = len(active)
    head = f"Found {total} problem{'s' if total != 1 else ''} in {name}: {_count(counts)}" if total else f"No problems found in {name} by {ran}"
    if result["summary"]["fixed"]:
        head += f"; {result['summary']['fixed']} fixed since the last scan"
    lines = [head, f"Scanners that ran: {ran}."]
    if gaps:
        lines.append(f"NOT checked, tell the owner:\n{gaps}")
    lines += [show(f) for f in active[:30]]
    if total > 30:
        lines.append(f"{total - 30} more are listed by findings_list.")
    if result["summary"]["ignored"]:
        lines.append(f"{result['summary']['ignored']} known ones are marked as accepted or false alarm and not repeated.")
    return ToolResult(head + (". Some checks did not run" if gaps else ""), "\n".join(lines), {"scan": result["id"], "counts": counts, "engines": result["engines"], "fixed": result["fixed"], "findings": [f["id"] for f in active[:200]]}, untrusted=f"scan of {name}", private=private)


async def findings_list(p: ListParams, ctx: ToolContext) -> ToolResult:
    app = ctx.app
    project_id = app.settings.current.active_project
    rows = app.security.findings(project_id, status=p.status, severity=p.severity, limit=p.limit)
    if not rows and project_id:
        scanned = app.db.scalar("SELECT count(*) FROM scans WHERE project_id=? AND status='done'", (project_id,))
        if not scanned:
            return ToolResult("This project was not scanned yet", "This project was not scanned yet. Run code_scan first.")
    name = app.projects.get(project_id)["name"] if project_id else "all projects"
    head = f"{len(rows)} finding{'s' if len(rows) != 1 else ''} in {name}"
    return ToolResult(head, "\n".join([head, *(show(r) + (f"\n  note: {r['note']}" if r["note"] else "") for r in rows)]), {"findings": rows}, untrusted=f"findings of {name}", private=_private(name))


def _assess_judge(p: UpdateParams, ctx: ToolContext) -> Assessment:
    found = ctx.app.security.finding(p.finding)
    hides = p.status in ("accepted", "false_positive")  # code that was read could talk a model into this
    return Assessment(Level.NORMAL, f"Mark '{found['title']}' as {p.status.replace('_', ' ')}", found["id"], "finding", detail={"why": p.note}, ask="it takes a finding off the list" if hides else "")


async def finding_update(p: UpdateParams, ctx: ToolContext) -> ToolResult:
    row = ctx.app.security.judge(p.finding, p.status, p.note)
    return ToolResult(f"Marked '{row['title']}' as {p.status.replace('_', ' ')}", data={"finding": row["id"], "status": row["status"]})


# -- running systems --------------------------------------------------------------------------------


async def _assess_web(p: WebParams, ctx: ToolContext) -> Assessment:
    app = ctx.app
    url = app.url_policy.parse(p.url)
    host = urlsplit(url).hostname or ""
    addresses = await app.security.addresses(host)
    here, scope = is_this_computer(addresses), app.security.scope_for(host, addresses)
    if here and urlsplit(url).port == app.url_policy.own_port:
        raise PolicyDenied("Tools may not call JARVIS's own control interface.")
    if p.deep:
        await app.security.require_scope(host)
        tools = [app.security.engines.info[e]["name"] for e in ("nuclei", "zap") if app.security.engines.available(e)[0]]
        if not tools:
            raise ToolError("Active website tests need Nuclei or ZAP. " + " ".join(f"{app.security.engines.info[e]['name']}: {app.security.engines.info[e]['install']}." for e in ("nuclei", "zap")))
        return Assessment(
            Level.ELEVATED, f"Test {host} actively for weaknesses", url, effects=frozenset({EGRESS}), origin=origin_of(url),
            detail={"tools": tools, "scope": scope["name"] if scope else "this computer", "why": "This sends hundreds of test requests to the site and can fill its logs."},
        )  # fmt: skip
    if not here and scope is None and any(not is_public_ip(a) for a in addresses):
        raise PolicyDenied(f"{host} is in your local network. Add a scope for it in the Cybersecurity Lab first.")
    return Assessment(Level.NORMAL, f"Check the website {host}", url, effects=frozenset({EGRESS}), origin=origin_of(url))


async def web_check(p: WebParams, ctx: ToolContext) -> ToolResult:
    app, began = ctx.app, time.time()
    lab = app.security
    url = app.url_policy.parse(p.url)
    host = urlsplit(url).hostname or ""
    addresses = await lab.addresses(host)
    here, scope = is_this_computer(addresses), lab.scope_for(host, addresses)
    found, facts = await net.look_at_site(url, own_port=app.settings.current.server.port, private_ok=here or scope is not None, in_scope=scope is not None)
    report: dict[str, dict[str, Any]] = {"builtin": {"status": "ok", "count": len(found)}}
    if p.deep:
        for engine in ("nuclei", "zap"):
            ok, why = lab.engines.available(engine)
            if not ok:
                report[engine] = {"status": "missing", "reason": why}
                continue
            try:
                extra = await getattr(lab.engines, engine)(url, set(), ctx.output)
                partial = getattr(extra, "partial", "")
                report[engine] = {"status": "partial", "count": len(extra), "reason": partial} if partial else {"status": "ok", "count": len(extra)}
                found += extra
            except (EngineError, OSError, ValueError, KeyError) as exc:
                report[engine] = {"status": "failed", "reason": str(exc)[:300]}
    result = lab.add_findings("web", url, found, report, began)
    _, gaps = _engines(ctx, {k: v for k, v in report.items() if k != "builtin"})
    tls = facts.get("tls") or {}
    lines = [
        f"{facts.get('final')} answered with status {facts.get('status')}, title '{facts.get('title', '')}', server '{facts.get('server') or 'not named'}'.",
        f"Encryption: {tls['version']}, certificate from {tls.get('issuer') or 'unknown'} valid until {tls.get('until')}." if tls else "No encryption.",
        f"{facts['requests']} ordinary requests were sent" + (", known paths of exposed files included." if here or scope else ". Paths of exposed files were not tried, because no scope covers this site."),
        *([f"Not checked:\n{gaps}"] if gaps else []), *(show(f) for f in result["findings"][:40]),
    ]  # fmt: skip
    head = f"{host}: {_count(result['counts']) or 'nothing conspicuous'}"
    return ToolResult(head, "\n".join(lines), {"scan": result["id"], "facts": facts, "counts": result["counts"], "engines": report, "findings": [f["id"] for f in result["findings"]]}, untrusted=host)


async def _assess_ports(p: PortParams, ctx: ToolContext) -> Assessment:
    host = p.host.strip()
    net.parse_ports(p.ports)
    if not host:
        return Assessment(Level.READ, "List the open ports of this computer", "this computer")
    addresses = await ctx.app.security.require_scope(host)
    if is_this_computer(addresses):
        return Assessment(Level.NORMAL, "Check the ports of this computer", host)
    scope = ctx.app.security.scope_for(host, addresses)
    return Assessment(Level.ELEVATED, f"Check which ports of {host} are open", host, effects=frozenset({EGRESS}), origin=host, detail={"addresses": addresses, "ports": p.ports or f"{len(net.COMMON_PORTS)} common ones", "scope": scope["name"] if scope else ""})


async def port_scan(p: PortParams, ctx: ToolContext) -> ToolResult:
    app, began = ctx.app, time.time()
    ports, host = net.parse_ports(p.ports), p.host.strip()
    if not host:
        import asyncio

        entries = [e for e in await asyncio.to_thread(net.listening) if not p.ports or e["port"] in ports]
        found = net.exposed(entries, "this computer")
        result = app.security.add_findings("ports", "this computer", found, {"ports": {"status": "ok", "count": len(found)}}, began)
        lines = [f"{e['port']} {e['service'] or 'unknown service'}: {e['program'] or 'program not visible'}, {'reachable from the network (if the firewall allows it)' if e['network'] else 'only from this computer'}" for e in entries]
        open_ones = sum(e["network"] for e in entries)
        return ToolResult(f"{len(entries)} ports are open on this computer, {open_ones} of them for the network", "\n".join([*lines, *(show(f) for f in result["findings"])]) or "No program is listening.", {"ports": entries, "scan": result["id"]}, private="open ports of this computer")
    addresses = await app.security.require_scope(host)
    address = next((a for a in addresses if ":" not in a), addresses[0])
    ctx.output(f"Checking {len(ports)} ports of {host} ({address})\n")
    entries = [{"port": n, "service": net.service_name(n), "network": True} for n in await net.open_ports(address, ports)]
    report: dict[str, dict[str, Any]] = {"ports": {"status": "ok", "count": len(entries)}}
    if p.versions and entries:
        ok, why = app.security.engines.available("nmap")
        if ok:
            try:
                known = {e["port"]: e for e in await app.security.engines.nmap(address, [e["port"] for e in entries], ctx.output)}
                entries = [{**e, **{k: v for k, v in known.get(e["port"], {}).items() if v}} for e in entries]
                report["nmap"] = {"status": "ok", "count": len(known)}
            except (EngineError, OSError, ValueError) as exc:
                report["nmap"] = {"status": "failed", "reason": str(exc)[:300]}
        else:
            report["nmap"] = {"status": "missing", "reason": why}
    result = app.security.add_findings("ports", host, net.exposed(entries, host), report, began)
    _, gaps = _engines(ctx, report)
    lines = [f"{e['port']} {e['service'] or 'unknown service'} {e.get('version', '')}".strip() for e in entries]
    head = f"{host} has {len(entries)} of {len(ports)} checked ports open"
    return ToolResult(head, "\n".join([head, *lines, *(show(f) for f in result["findings"]), *([f"Not checked:\n{gaps}"] if gaps else [])]), {"ports": entries, "scan": result["id"], "engines": report}, untrusted=host)


# -- this computer ------------------------------------------------------------------------------------


def _assess_malware(p: MalwareParams, ctx: ToolContext) -> Assessment:
    path = ctx.app.path_policy.check(p.path)
    if not path.exists():
        raise ToolError(f"{path} does not exist.")
    return Assessment(Level.READ, f"Check {path.name or path} for malware", str(path))


async def malware_scan(p: MalwareParams, ctx: ToolContext) -> ToolResult:
    app, began = ctx.app, time.time()
    path = app.path_policy.check(p.path)
    found: list[Finding] = []
    report: dict[str, dict[str, Any]] = {}
    for engine in ("yara", "defender"):
        ok, why = app.security.engines.available(engine)
        if not ok:
            report[engine] = {"status": "missing", "reason": why}
            continue
        try:
            results = await getattr(app.security.engines, engine)(path, set(), ctx.output)
            report[engine] = {"status": "ok", "count": len(results)}
            found += results
        except (EngineError, OSError) as exc:
            report[engine] = {"status": "failed", "reason": str(exc)[:300]}
    ran, gaps = _engines(ctx, report)
    if ran == "none":
        raise ToolError(f"No malware scanner could run.\n{gaps}")
    result = app.security.add_findings("malware", str(path), found, report, began)
    count = sum(f["severity"] != "info" for f in result["findings"])
    head = f"{count} suspicious file{'s' if count != 1 else ''} in {path.name or path}" if count else f"{ran} found nothing in {path.name or path}"
    lines = [head, f"Scanners that ran: {ran}. The files were only read, never started.", *([f"Not checked:\n{gaps}"] if gaps else []), *(show(f) for f in result["findings"][:40])]
    if not count:
        lines.append("That is no proof that a file is harmless.")
    return ToolResult(head, "\n".join(lines), {"scan": result["id"], "engines": report, "findings": [f["id"] for f in result["findings"]]}, untrusted=f"files in {path.name}")


async def scanner_status(_p: NoParams, ctx: ToolContext) -> ToolResult:
    rows = await ctx.app.security.engines.status()
    lines = [f"{r['name']}: {'ready' + (' ' + r['version'] if r['version'] else '') if r['available'] else r['reason']} - {r['finds']}" for r in rows]
    ready = sum(r["available"] for r in rows)
    return ToolResult(f"{ready} of {len(rows)} scanners are ready", "\n".join(lines), {"scanners": rows})


async def events_check(p: EventParams, ctx: ToolContext) -> ToolResult:
    app, began = ctx.app, time.time()
    try:
        data = await ev.collect(app, p.hours)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    found, gaps, own = ev.judge(data), ev.not_read(data), ev.own_warnings(app, p.hours)
    result = app.security.add_findings("events", "this computer", found, {"events": {"status": "ok" if len(data) > 1 else "missing", "count": len(found), "reason": "; ".join(f"{k}: {v}" for k, v in gaps.items())[:500]}}, began)
    count = len(result["findings"])
    head = f"{count} sign{'s' if count != 1 else ''} of trouble on this computer: {_count(result['counts'])}" if count else "No signs of trouble in what could be read"
    lines = [head, *ev.facts(data, p.hours), *(show(f) for f in result["findings"][:30])]
    if own:
        lines.append(f"JARVIS itself noticed {len(own)} warnings: " + "; ".join(sorted({f"{e['action']} ({e['target']})" for e in own})[:8]))
    if gaps:
        lines.append("Could not be read:\n" + "\n".join(f"- {k}: {v}" for k, v in gaps.items()))
    return ToolResult(head + (f"; {len(gaps)} sources could not be read" if gaps else ""), "\n".join(lines), {"scan": result["id"], "counts": result["counts"], "unread": gaps, "own": own[:50], "findings": [f["id"] for f in result["findings"]]}, untrusted="logs of this computer", private="the security logs of this computer")


# -- scopes, for the owner only -------------------------------------------------------------------------


def _assess_scope(p: ScopeParams, _ctx: ToolContext) -> Assessment:
    return Assessment(Level.ELEVATED, "Allow active security tests", ", ".join(p.targets)[:300], detail={"hours": p.hours})


async def scope_grant(p: ScopeParams, ctx: ToolContext) -> ToolResult:
    scope = ctx.app.security.grant(p.name, p.targets, p.statement, p.hours)
    return ToolResult(f"Active tests of {', '.join(scope['targets'])} are allowed for {p.hours:g} hours", data=scope)


async def scope_revoke(p: ScopeIdParams, ctx: ToolContext) -> ToolResult:
    ctx.app.security.revoke(p.scope)
    return ToolResult("The scope ended. No more active tests there.")


def _has_network_tools(app: Jarvis) -> tuple[bool, str]:
    return (True, "") if app.settings.current.security_lab.active_testing else (False, "Switch on active testing first.")


def tools() -> list[Tool]:
    common: dict[str, Any] = {"category": "security"}
    listed = {"type": "object", "properties": {"scan": {"type": "string"}, "counts": {"type": "object", "properties": {s: {"type": "integer"} for s in SEVERITIES}}, "findings": {"type": "array", "items": {"type": "string"}}}}
    return [
        Tool("code_scan", "Scan a project", "Scan the open project for security problems with real scanners.", ScanParams, Level.READ, code_scan, assess=_assess_scan, timeout_s=3600, serial=True, returns=listed, method="child process", **common),
        Tool("findings_list", "List findings", "Security findings of the open project, most serious first.", ListParams, Level.READ, findings_list, method="in process", **common),
        Tool("finding_update", "Judge a finding", "Record what reading the code showed about a finding.", UpdateParams, Level.NORMAL, finding_update, assess=_assess_judge, method="in process", **common),
        Tool("web_check", "Check a website", "Check headers, encryption, cookies and exposed files of a website.", WebParams, Level.NORMAL, web_check, assess=_assess_web, timeout_s=3600, returns=listed, method="network", **common),
        Tool("port_scan", "Check ports", "Open ports of this computer, or of a host in an authorized scope.", PortParams, Level.READ, port_scan, assess=_assess_ports, timeout_s=900, serial=True, method="network", **common),
        Tool("malware_scan", "Check for malware", "Check a file or folder with YARA and Defender. Starts nothing, deletes nothing.", MalwareParams, Level.READ, malware_scan, assess=_assess_malware, timeout_s=3600, serial=True, returns=listed, method="child process", **common),
        Tool("scanner_status", "Show scanners", "Which security scanners are installed.", NoParams, Level.READ, scanner_status, timeout_s=60, method="child process", **common),
        Tool("events_check", "Check this computer", "Look for signs of an attack: Windows logs, autostart, antivirus, firewall.", EventParams, Level.READ, events_check, timeout_s=150, serial=True, returns=listed, method="child process", **common),
        Tool("scope_grant", "Allow active tests", "Allow active tests of systems the owner is responsible for.", ScopeParams, Level.ELEVATED, scope_grant, assess=_assess_scope, owner_only=True, available=_has_network_tools, method="in process", **common),
        Tool("scope_revoke", "End active tests", "End a scope.", ScopeIdParams, Level.NORMAL, scope_revoke, owner_only=True, method="in process", **common),
    ]  # fmt: skip
