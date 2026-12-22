"""Runs the real scanners against a project with known problems, a local website and the real osv.dev.

CI installs fixed versions of them. On your own computer: install the scanners, then set JARVIS_LIVE_SCANNERS=1.
"""

import json
import shutil

import pytest
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from jarvis.security.permissions import Requester

from .test_seclab import VULNERABLE, Server, _weak

pytestmark = pytest.mark.live_scanners
OWNER = Requester("owner", "ui")


async def use(app, tool, **args):
    return await app.executor.execute(tool, args, OWNER)


async def git(app, root, *args):
    done = await app.processes.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args], cwd=str(root))
    assert done.exit_code == 0, done.output


@pytest.fixture
async def shop(app):
    root = app.work / "shop"
    root.mkdir()
    token = "ghp_" + "kF9xQ2mV7bR4tY8wZ1nC6dH3jL5pS0aG9eUi"
    (root / "app.py").write_text(VULNERABLE)
    (root / "old.py").write_text(f'TOKEN = "{token}"\n')
    (root / "Dockerfile").write_text("FROM python:3.12\nCOPY . .\nCMD python app.py\n")
    (root / "requirements.txt").write_text("flask==2.0.0\n")
    (root / "package-lock.json").write_text(json.dumps({"name": "shop", "version": "1.0.0", "lockfileVersion": 3, "packages": {"": {"name": "shop", "version": "1.0.0", "dependencies": {"lodash": "4.17.20"}}, "node_modules/lodash": {"version": "4.17.20", "resolved": "https://registry.npmjs.org/lodash/-/lodash-4.17.20.tgz", "integrity": "sha512-PlhdFcillOINfeV7Ni6oF1TAEayyZBoZ8bcshTHqOYJYlrqzRK5hagpagky5o4HfCzzd1TRkXPMFq6cKk9rGmA=="}}}))
    await git(app, root, "init", "-q")
    await git(app, root, "add", "-A")
    await git(app, root, "commit", "-q", "-m", "one")
    (root / "old.py").write_text("TOKEN = None\n")
    (root / "config.py").write_text(f'GITHUB = "{token[:-4]}XyZ7"\n')
    await git(app, root, "commit", "-qam", "two")
    await app.projects.open("shop")
    return root


@pytest.mark.parametrize("engine", ["semgrep", "gitleaks", "osv-scanner", "trivy", "yara", "nmap", "nuclei", "zap"])
async def test_installed_and_recognized(app, engine):
    ok, why = app.security.engines.available(engine)
    assert ok, why
    assert engine == "zap" or await app.security.engines.version(engine)


async def test_whole_project(app, shop, record_property):
    """Everything together, as the owner starts it. Each engine has to finish, and each has to find what it is for."""
    result = await use(app, "code_scan")
    engines = result.data["engines"]
    record_property("project scan", json.dumps(engines))
    assert {e: r["status"] for e, r in engines.items()} == dict.fromkeys(("builtin", "semgrep", "gitleaks", "osv-scanner", "trivy"), "ok"), engines
    found = app.security.findings(limit=1000)
    by = {(f["file"], f["category"]): f for f in found}
    assert "semgrep" in by["app.py", "code"]["engine"]
    assert "gitleaks" in by["config.py", "secret"]["engine"] and "kF9xQ2mV7bR4tY8wZ1nC" not in json.dumps(found)
    history = [f for f in found if f["file"] == "old.py"]
    assert history and "history" in history[0]["rule"]  # deleted from the file, still in Git
    lodash = [f for f in found if f["title"].startswith("lodash 4.17.20")]
    assert any("osv-scanner" in f["engine"] and "trivy" in f["engine"] for f in lodash) and all("4.17.21" in f["remediation"] or "4.17.23" in f["remediation"] or "4.18" in f["remediation"] for f in lodash), [f["remediation"] for f in lodash]
    assert any(f["category"] == "container" and "trivy" in f["engine"] for f in found)


async def test_osv_without_the_program(app, shop, monkeypatch, record_property):
    app.settings.update({"security_lab": {"engines_off": ["osv-scanner", "trivy"]}})
    result = await use(app, "code_scan", kinds=["dependencies"])
    found = app.security.findings(category="dependency")
    record_property("osv.dev", f"{result.summary}; {[(f['rule'], f['severity'], f['remediation'][:60]) for f in found]}")
    assert any(f["rule"] == "CVE-2023-30861" and "2.2.5" in f["remediation"] for f in found) and any("lodash" in f["title"] for f in found)


async def test_container_image(app, record_property):
    result = await use(app, "code_scan", image="ghcr.io/aquasecurity/trivy-test-images:alpine-310")
    record_property("image", result.summary)
    assert result.ok and app.security.findings(category="dependency"), result.content[:1500]


async def test_ports_with_versions(app, record_property):
    with Server([Route("/", _weak)]) as site:
        result = await use(app, "port_scan", host="127.0.0.1", ports=str(site.port), versions=True)
    record_property("nmap", str(result.data))
    assert result.data["engines"]["nmap"]["status"] == "ok" and result.data["ports"][0]["version"]


async def test_active_website_tests(app, record_property):
    routes = [Route("/", _weak), Route("/.git/HEAD", lambda r: PlainTextResponse("ref: refs/heads/main\n")), Route("/.git/config", lambda r: PlainTextResponse("[core]\n\trepositoryformatversion = 0\n"))]
    with Server(routes) as site:
        result = await use(app, "web_check", url=f"http://127.0.0.1:{site.port}/", deep=True)
    engines = {f["engine"] for f in app.security.findings(category="web", limit=1000)}
    record_property("website", f"{json.dumps(result.data.get('engines'))} {result.summary}")
    assert {e: r["status"] for e, r in result.data["engines"].items()} == {"builtin": "ok", "nuclei": "ok", "zap": "ok"}, result.content[:2000]
    assert {"nuclei", "zap"} <= engines


def test_no_scanner_is_quietly_missing():
    assert all(shutil.which(p) for p in ("gitleaks", "osv-scanner", "trivy", "nmap", "nuclei", "zap.sh"))
