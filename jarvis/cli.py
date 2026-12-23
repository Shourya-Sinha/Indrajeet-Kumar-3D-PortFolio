"""The `jarvis` command: start, pair a browser, ask from the terminal, check the installation."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import logging.handlers
import os
import shutil
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import __version__
from .config.paths import Paths


def _say(text: str = "") -> None:
    try:
        print(text, flush=True)
    except UnicodeEncodeError:  # an old console code page
        print(text.encode("ascii", "replace").decode(), flush=True)


# -- talking to a running instance --------------------------------------------------------------------


def _running(paths: Paths) -> dict[str, Any] | None:
    try:
        info = json.loads(paths.runtime_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        with urlopen(f"http://{info['host']}:{info['port']}/api/hello", timeout=3) as answer:
            return info if json.load(answer).get("app") == "JARVIS" else None
    except (URLError, OSError, ValueError):
        return None


def _call(info: dict[str, Any], method: str, path: str, body: Any = None, timeout: float = 30) -> Any:
    data = None if body is None else json.dumps(body).encode()
    request = Request(f"http://{info['host']}:{info['port']}/api{path}", data, {"Authorization": f"Control {info['token']}", "Content-Type": "application/json"}, method=method)
    try:
        with urlopen(request, timeout=timeout) as answer:  # noqa: S310
            return json.load(answer)
    except HTTPError as exc:
        try:
            message = json.load(exc).get("error", str(exc))
        except ValueError:
            message = str(exc)
        raise SystemExit(f"JARVIS says: {message}") from exc


def _need(paths: Paths) -> dict[str, Any]:
    info = _running(paths)
    if info is None:
        raise SystemExit("JARVIS is not running. Start it with: jarvis start")
    return info


# -- commands --------------------------------------------------------------------------------------------


def _logging(paths: Paths, verbose: bool) -> None:
    file = logging.handlers.RotatingFileHandler(paths.logs / "jarvis.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    file.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    console.setLevel(logging.DEBUG if verbose else logging.WARNING)
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, handlers=[file, console], force=True)
    for noisy in ("httpx", "httpcore", "asyncio", "faster_whisper", "comtypes", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


class _Redacting(logging.Filter):
    """Keys never reach the log file, whoever writes the line."""

    def __init__(self, redact: Any) -> None:
        super().__init__()
        self._redact = redact

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = self._redact(record.getMessage()), ()
        return True


def _show_panel(url: str, app_window: bool) -> None:
    """A window of its own when Edge or Chrome is there, otherwise the usual browser."""
    if app_window and sys.platform == "win32":
        for root in (os.environ.get(k, "") for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")):
            for program in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
                exe = Path(root) / program
                if root and exe.is_file():
                    import subprocess

                    subprocess.Popen([str(exe), f"--app={url}", "--window-size=1440,900"], close_fds=True)
                    return
    webbrowser.open(url)


def start(args: argparse.Namespace) -> int:
    paths = Paths(args.home).ensure()
    if info := _running(paths):
        code = _call(info, "POST", "/link")["code"]
        url = f"http://localhost:{info['port']}/#pair={code}"
        _say(f"JARVIS is already running. Opening {url}")
        if not args.no_browser:
            _show_panel(url, not args.tab)
        return 0
    import uvicorn

    from .api.server import WEB, create_app
    from .runtime import Jarvis

    _logging(paths, args.verbose)
    os.chdir(paths.home)  # Windows looks for programs in the current folder first, and that could be a downloaded one
    jarvis = Jarvis(paths.home)
    for handler in logging.getLogger().handlers:
        handler.addFilter(_Redacting(jarvis.secrets.redact))
    server = jarvis.settings.current.server
    host, port = args.host or server.host, args.port or server.port
    jarvis.url_policy.own_port = port
    if port != server.port:
        jarvis.settings.update({"server": {"port": port}})
    app = create_app(jarvis, host=host, port=port)
    code = app.state.sessions.new_code(args.pair_minutes)
    runner = uvicorn.Server(uvicorn.Config(app, host, port, log_level="debug" if args.verbose else "warning", access_log=False, ws_max_size=2_000_000, timeout_graceful_shutdown=5, server_header=False))

    async def main() -> None:
        serving = asyncio.create_task(runner.serve())
        while not runner.started and not serving.done():  # noqa: ASYNC110 - uvicorn has no event for this
            await asyncio.sleep(0.05)
        if runner.started:
            url = f"http://localhost:{port}/#pair={code}"
            _say(f"JARVIS {__version__} is running.\n  Control panel: {url}\n  Pairing code:  {code}  (once, for {args.pair_minutes:g} minutes)\n  Data folder:   {paths.home}\n  Stop with Ctrl+C or 'jarvis stop'.")
            if host not in ("127.0.0.1", "localhost", "::1"):
                _say(f"  WARNING: listening on {host}, so other computers can reach this page. They still need a pairing code.")
            if not (WEB / "index.html").is_file():
                _say("  The control panel is not built yet: cd ui && npm ci && npm run build")
            if not args.no_browser:
                _show_panel(url, not args.tab)
        stop = asyncio.create_task(app.state.shutdown.wait())
        await asyncio.wait({serving, stop}, return_when=asyncio.FIRST_COMPLETED)
        runner.should_exit = True
        await serving
        stop.cancel()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        return 0
    if not runner.started:
        _say(f"JARVIS could not start on port {port}. Another program may use it; try: jarvis start --port 8766")
        return 1
    return 0


def link(args: argparse.Namespace) -> int:
    info = _need(Paths(args.home))
    code = _call(info, "POST", "/link")["code"]
    _say(f"Pairing code: {code}\nOr open: http://localhost:{info['port']}/#pair={code}")
    return 0


def stop(args: argparse.Namespace) -> int:
    paths = Paths(args.home)
    info = _need(paths)
    _call(info, "POST", "/shutdown")
    for _ in range(60):
        if _running(paths) is None:
            _say("JARVIS stopped.")
            return 0
        time.sleep(0.25)
    _say(f"JARVIS is still closing (process {info['pid']}).")
    return 1


def ask(args: argparse.Namespace) -> int:
    info = _need(Paths(args.home))
    run = _call(info, "POST", "/ask", {"text": " ".join(args.text)})
    asked: set[str] = set()
    while True:
        row = _call(info, "GET", f"/runs/{run['run_id']}")
        if row["status"] not in ("queued", "running"):
            break
        for a in _call(info, "GET", "/approvals?limit=1")["pending"]:
            if a["run_id"] == run["run_id"] and a["id"] not in asked:
                asked.add(a["id"])
                _say(f"[waiting for your approval in the control panel: {a['summary']}]")
        time.sleep(0.3)
    messages = _call(info, "GET", f"/conversations/{run['conversation_id']}")["messages"]
    _say(next((m["content"] for m in reversed(messages) if m["run_id"] == run["run_id"] and m["role"] == "assistant"), row.get("error") or ""))
    return 0 if row["status"] == "done" else 1


def estop(args: argparse.Namespace) -> int:
    _call(_need(Paths(args.home)), "POST", "/estop", {"text": "jarvis estop in the terminal"})
    _say("Emergency stop is on. Reset it in the control panel.")
    return 0


def make_backup(args: argparse.Namespace) -> int:
    paths = Paths(args.home)
    if info := _running(paths):
        name = _call(info, "POST", "/backups", timeout=300)["name"]
    else:
        from .memory import backup
        from .runtime import Jarvis

        jarvis = Jarvis(paths.home, detect_hardware=False)
        name = backup.create(jarvis).name
        jarvis.db.close()
    _say(f"Saved {paths.backups / name}. API keys are not part of a backup.")
    return 0


def autostart(args: argparse.Namespace) -> int:
    """An entry in the owner's own autostart list, only when asked for."""
    if sys.platform != "win32":
        _say("This works on Windows only.")
        return 1
    import winreg

    program = Path(sys.executable).with_name("pythonw.exe")
    command = f'"{program if program.is_file() else sys.executable}" -P -m jarvis start --no-browser'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
        if args.state == "on":
            winreg.SetValueEx(key, "JARVIS", 0, winreg.REG_SZ, command)
            _say("JARVIS starts with Windows from now on. Turn it off with: jarvis autostart off")
        else:
            try:
                winreg.DeleteValue(key, "JARVIS")
            except FileNotFoundError:
                pass
            _say("JARVIS does not start with Windows.")
    return 0


def doctor(args: argparse.Namespace) -> int:
    """What works on this computer, what is missing, and how to get it."""
    from .api.server import WEB
    from .core.extras import how_to_add
    from .runtime import Jarvis

    paths = Paths(args.home).ensure()
    lines: list[tuple[str, str, str]] = []

    def check(name: str, ok: bool | None, detail: str) -> None:
        lines.append(({True: "ok", False: "MISSING", None: "optional"}[ok], name, detail))

    check("Python", sys.version_info >= (3, 11), sys.version.split()[0])
    check("Control panel", (WEB / "index.html").is_file(), "built" if (WEB / "index.html").is_file() else "run: cd ui && npm ci && npm run build")
    jarvis = Jarvis(paths.home)

    async def look() -> None:
        jarvis.loop = asyncio.get_running_loop()
        hw = jarvis.hardware
        check("Hardware", True, f"{hw.get('cpu') or 'processor'}, {round(hw.get('ram_mb', 0) / 1024)} GB memory, graphics: {', '.join(hw.get('adapters') or []) or 'none found'}{' (CUDA)' if hw.get('cuda') else ''}")
        local = await jarvis.models.local_status()
        names = [m["name"] for m in local["models"]]
        check("Ollama", bool(local.get("running")), f"version {local.get('version')}, models: {', '.join(names) or 'none yet'}" if local.get("running") else "not running. Get it from ollama.com, then start it")
        for m in jarvis.settings.current.models:
            if m.provider == "ollama":
                check(f"Model {m.model}", m.model in names, "installed" if m.model in names else f"download it on the AI Models page, or run: ollama pull {m.model}")
        cloud = [p.name for p in jarvis.settings.current.providers if p.locality == "cloud"]
        check("Cloud providers", None if not cloud else True, ", ".join(cloud) or "none set up; add a free one on the AI Models page")
        ok, why = jarvis.desktop.available()
        check("Desktop control", ok if sys.platform == "win32" else None, why or "ready")
        ok, why = jarvis.browser.available()
        check("Browser control", True if ok else None, why or "ready")
        speech = jarvis.voice.models.status()
        check("Speech packages", True if speech["stt"]["runtime"] and speech["wake"]["runtime"] else None, "installed" if speech["stt"]["runtime"] else how_to_add("voice"))
        ready = [s["id"] for s in speech["stt"]["sizes"] if s["installed"]]
        check("Speech recognition model", True if ready else None, ", ".join(ready) or "download it in Settings > Voice")
        sound = jarvis.voice.host.devices()
        check("Microphone", True if sound["inputs"] else None, ", ".join(sound["inputs"][:3]) or sound["error"] or "none found")
        for tool, why_not in (("git", "git-scm.com"),):
            check(tool, True if shutil.which(tool) else None, shutil.which(tool) or why_not)
        for s in await jarvis.security.engines.status():
            if s["id"] not in ("builtin", "osv", "ports", "events"):
                check(f"Scanner {s['name']}", True if s["available"] else None, s["version"] or ("ready" if s["available"] else s["reason"]))
        await jarvis.router.close()

    asyncio.run(look())
    jarvis.db.close()
    width = max(len(n) for _, n, _ in lines)
    for state, name, detail in lines:
        _say(f"{state:<9}{name:<{width + 2}}{detail}")
    missing = [n for s, n, _ in lines if s == "MISSING"]
    _say(f"\n{'Everything needed is there.' if not missing else 'Still needed: ' + ', '.join(missing)}")
    return 1 if missing else 0


def main(argv: list[str] | None = None) -> int:
    if sys.stdout is None or sys.stderr is None:  # started from the Start menu, without a console window
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    parser = argparse.ArgumentParser(prog="jarvis", description="Your private assistant on this computer.")
    parser.add_argument("--version", action="version", version=f"JARVIS {__version__}")
    parser.add_argument("--home", help="data folder (default: the usual place for your system)")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("start", help="start JARVIS and open the control panel")
    p.add_argument("--port", type=int)
    p.add_argument("--host", help="address to listen on; leave it out unless you know why")
    p.add_argument("--no-browser", action="store_true", help="do not open the control panel")
    p.add_argument("--tab", action="store_true", help="open it as a browser tab instead of its own window")
    p.add_argument("--pair-minutes", type=float, default=10, help=argparse.SUPPRESS)
    p.add_argument("--verbose", action="store_true")
    p.set_defaults(run=start)
    for name, run, text in (("stop", stop, "stop the running JARVIS"), ("link", link, "show a new pairing code"), ("estop", estop, "emergency stop"), ("backup", make_backup, "save a backup"), ("doctor", doctor, "check what is installed and what is missing")):
        commands.add_parser(name, help=text).set_defaults(run=run)
    p = commands.add_parser("ask", help="ask from the terminal")
    p.add_argument("text", nargs="+")
    p.set_defaults(run=ask)
    p = commands.add_parser("autostart", help="start JARVIS with Windows, or not")
    p.add_argument("state", choices=("on", "off"))
    p.set_defaults(run=autostart)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
