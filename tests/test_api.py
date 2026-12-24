"""The server behind the control panel, over real HTTP and WebSocket: pairing, attacks from other websites, every page's data."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
import websockets

from jarvis.api.server import create_app, host_name
from jarvis.core.metrics import CATALOG
from jarvis.security.permissions import Requester

SECRET = "good-key-123456"


@pytest.fixture
async def panel(app):
    """A paired control panel on a real port."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    api = create_app(app, manage=False)
    server = uvicorn.Server(uvicorn.Config(api, "127.0.0.1", port, log_level="critical", access_log=False))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    base = f"http://127.0.0.1:{port}"
    async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30) as bare:
        token = (await bare.post("/session", json={"code": api.state.sessions.new_code(), "label": "test"})).json()["token"]
        async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30, headers={"Authorization": f"Bearer {token}"}) as http:
            yield SimpleNamespace(http=http, bare=bare, token=token, port=port, base=base, api=api, sessions=api.state.sessions)
    server.should_exit = True
    await task


async def ok(answer):
    assert answer.status_code == 200, (answer.status_code, answer.text)
    return answer.json()


def live(panel, **extra):
    return websockets.connect(f"ws://127.0.0.1:{panel.port}/api/ws", **extra)


async def until(ws, kind, seconds=10, **match):
    async with asyncio.timeout(seconds):
        while True:
            raw = await ws.recv()
            if isinstance(raw, bytes):
                continue
            event = json.loads(raw)
            if event["type"] == kind and all(event["data"].get(k) == v for k, v in match.items()):
                return event


class TestPairing:
    async def test_nothing_without_a_token(self, panel):
        assert (await ok(await panel.bare.get("/hello"))) == {"app": "JARVIS", "version": "1.0.0", "paired": False}
        for path in ("/boot", "/settings", "/audit", "/conversations"):
            assert (await panel.bare.get(path)).status_code == 401
        assert (await panel.bare.get("/boot", headers={"Authorization": "Bearer nonsense"})).status_code == 401
        assert (await panel.http.get("/hello")).json()["paired"] is True

    async def test_a_code_works_once_and_in_any_spelling(self, panel):
        code = panel.sessions.new_code()
        assert (await panel.bare.post("/session", json={"code": code.lower().replace("-", " ")})).status_code == 200
        assert (await panel.bare.post("/session", json={"code": code})).status_code == 403

    async def test_guessing_is_stopped(self, app, panel):
        for _ in range(10):
            assert (await panel.bare.post("/session", json={"code": "AAAA-AAAA"})).status_code == 403
        good = panel.sessions.new_code()
        answer = await panel.bare.post("/session", json={"code": good})
        assert answer.status_code == 403 and "Too many" in answer.json()["error"] and app.audit.search(kind="security", status="blocked")

    async def test_codes_expire_and_sessions_end(self, app, panel):
        assert (await panel.bare.post("/session", json={"code": panel.sessions.new_code(minutes=-1)})).status_code == 403
        second = (await panel.bare.post("/session", json={"code": panel.sessions.new_code()})).json()["token"]
        assert [s["this"] for s in await ok(await panel.http.get("/sessions"))].count(True) == 1
        assert (await ok(await panel.http.delete("/sessions")))["ended"] == 1
        assert (await panel.bare.get("/boot", headers={"Authorization": f"Bearer {second}"})).status_code == 401
        app.db.execute("UPDATE sessions SET expires_at=?", (time.time() - 1,))
        assert (await panel.http.get("/boot")).status_code == 401

    async def test_the_token_is_stored_as_a_hash_only(self, app, panel):
        assert panel.token not in json.dumps(app.db.query("SELECT * FROM sessions"))


class TestOtherWebsites:
    async def test_foreign_host_names(self, panel):
        """DNS rebinding: a page whose name suddenly points at this computer."""
        for host in ("evil.example", f"evil.example:{panel.port}", "localhost.evil.example"):
            assert (await panel.http.get("/boot", headers={"Host": host})).status_code == 421
        for host in (f"localhost:{panel.port}", f"127.0.0.1:{panel.port}", f"[::1]:{panel.port}"):
            assert (await panel.http.get("/boot", headers={"Host": host})).status_code == 200
        assert [host_name(h) for h in ("a:1", "[::1]:8", "[::1]", "A.b")] == ["a", "[::1]", "[::1]", "a.b"]

    async def test_requests_from_other_pages(self, panel):
        for origin in ("https://evil.example", "null", "http://127.0.0.1:1"):
            assert (await panel.http.post("/estop", json={}, headers={"Origin": origin})).status_code == 403
            assert (await panel.bare.post("/session", json={"code": panel.sessions.new_code()}, headers={"Origin": origin})).status_code == 403
        assert (await panel.http.post("/stop", headers={"Origin": panel.base})).status_code == 200

    async def test_the_owner_can_allow_a_name(self, app, panel):
        app.settings.update({"server": {"allowed_hosts": ["*.preview.example"], "allow_embedding": True}})
        answer = await panel.http.get("/boot", headers={"Host": "8765-x.preview.example"})
        assert answer.status_code == 200 and "frame-ancestors *" in answer.headers["content-security-policy"] and "x-frame-options" not in answer.headers

    async def test_security_headers(self, panel):
        answer = await panel.http.get("/boot")
        policy = answer.headers["content-security-policy"]
        assert "script-src 'self';" in policy and "frame-ancestors 'none'" in policy and "'unsafe-eval'" not in policy and answer.headers["cache-control"] == "no-store" and answer.headers["x-content-type-options"] == "nosniff"

    async def test_live_connection_is_guarded_too(self, panel):
        with pytest.raises(websockets.exceptions.InvalidStatus):
            async with live(panel, origin="https://evil.example"):
                pass
        async with live(panel) as ws:
            await ws.send(json.dumps({"type": "auth", "token": "wrong"}))
            with pytest.raises(websockets.exceptions.ConnectionClosed) as closed:
                await ws.recv()
            assert closed.value.rcvd.code == 4401

    async def test_files_outside_are_not_served(self, app, panel):
        (app.paths.home / "captures" / "a.png").write_bytes(b"png")
        assert (await panel.http.get("/captures/a.png")).status_code == 200
        for path in ("/captures/..%2Fsettings.json", "/captures/%2e%2e%2fvault.key", "/backups/..%2Fjarvis.db"):
            assert (await panel.http.get(path)).status_code == 404
        async with httpx.AsyncClient(base_url=panel.base) as http:
            for path in ("/../pyproject.toml", "/%2e%2e/cli.py", "/..%5c..%5cpyproject.toml"):
                assert "jarvis-desktop" not in (await http.get(path)).text

    async def test_a_website_cannot_make_the_server_look_at_other_places(self, panel, monkeypatch):
        """No pairing is needed for these addresses. On Windows, only looking at a network folder signs in to its server."""
        looked = []
        for name in ("resolve", "is_file", "exists", "stat"):
            real = getattr(Path, name)
            monkeypatch.setattr(Path, name, lambda self, *a, _real=real, **kw: (looked.append(str(self)), _real(self, *a, **kw))[1])
        async with httpx.AsyncClient(base_url=panel.base) as http:
            for path in ("/%5C%5Cevil.example%5Cshare%5Cx", "//evil.example/share/x", "/%2F%2Fevil.example/share", "/C:/Windows/win.ini", "/C%3A%5CWindows%5Cwin.ini", "/a/..%2F..%2Fx", "/%5C%5C%3F%5CUNC%5Cevil.example%5Cs", "/.%2Fcli.py"):
                assert (await http.get(path)).status_code == 200  # the start page
        assert not [p for p in looked if "evil" in p or "Windows" in p or ".." in p]

    async def test_a_browser_that_was_signed_out_hears_nothing_more(self, app, panel):
        other = (await ok(await panel.bare.post("/session", json={"code": panel.sessions.new_code(), "label": "phone"})))["token"]
        async with live(panel) as mine, live(panel) as theirs:
            await mine.send(json.dumps({"type": "auth", "token": panel.token}))
            await theirs.send(json.dumps({"type": "auth", "token": other}))
            await until(mine, "ready"), await until(theirs, "ready")
            panel.sessions.end_others(panel.token)
            async with asyncio.timeout(5):
                with pytest.raises(websockets.exceptions.ConnectionClosed) as closed:
                    while True:
                        await theirs.recv()
            assert closed.value.rcvd.code == 4401
            app.notify("Test", "still here", speak=False)
            assert (await until(mine, "notification"))["data"]["text"] == "still here"


class TestRequests:
    async def test_from_question_to_answer(self, panel, fleet):
        fleet.scripts["g1"] = [{"text": "Assam grows the most tea."}]
        async with live(panel) as ws:
            await ws.send(json.dumps({"type": "auth", "token": panel.token}))
            assert json.loads(await ws.recv())["type"] == "ready"
            asked = await ok(await panel.http.post("/ask", json={"text": "tell me something about tea"}))
            done = await until(ws, "run.finished", run_id=asked["run_id"])
        assert done["data"]["text"] == "Assam grows the most tea." and done["data"]["models"][0]["label"] == "Gem One"
        opened = await ok(await panel.http.get(f"/conversations/{asked['conversation_id']}"))
        assert [m["role"] for m in opened["messages"]] == ["user", "assistant"] and opened["messages"][1]["meta"]["models"]
        assert (await ok(await panel.http.get("/conversations?query=assam")))[0]["id"] == asked["conversation_id"]
        assert (await ok(await panel.http.get(f"/runs/{asked['run_id']}")))["status"] == "done"
        await ok(await panel.http.patch(f"/conversations/{asked['conversation_id']}", json={"title": "Tea"}))
        await ok(await panel.http.delete(f"/conversations/{asked['conversation_id']}"))
        assert (await panel.http.get(f"/conversations/{asked['conversation_id']}")).status_code == 404

    async def test_missed_events_are_sent_again(self, app, panel):
        first = app.bus.last_seq
        app.notify("One", "first", speak=False)
        async with live(panel) as ws:
            await ws.send(json.dumps({"type": "auth", "token": panel.token, "since": first}))
            assert json.loads(await ws.recv())["complete"] is True
            assert (await until(ws, "notification"))["data"]["text"] == "first"

    async def test_stop(self, app, panel, fleet):
        fleet.scripts["g1"] = [{"text": "word " * 50, "slow": 0.05}]
        asked = await ok(await panel.http.post("/ask", json={"text": "tell me a long story"}))
        await asyncio.sleep(0.2)
        assert (await ok(await panel.http.post("/stop")))["stopped"] == 1
        await asyncio.sleep(0.1)
        assert (await ok(await panel.http.get(f"/runs/{asked['run_id']}")))["status"] == "cancelled"


class TestPermissions:
    async def test_approval_through_the_panel(self, app, panel):
        target = app.work / "a.txt"
        task = asyncio.create_task(app.executor.execute("file_write", {"path": str(target), "content": "x"}, Requester("agent:file", "text", "r1")))
        async with asyncio.timeout(5):
            while not (pending := (await ok(await panel.http.get("/approvals")))["pending"]):
                await asyncio.sleep(0.02)
        app.desktop._last_input = time.monotonic()  # JARVIS itself just clicked
        refused = await panel.http.post(f"/approvals/{pending[0]['id']}", json={"approve": True})
        assert refused.status_code == 403 and "Press the button again" in refused.json()["error"] and not target.exists()
        app.desktop._last_input = 0
        await ok(await panel.http.post(f"/approvals/{pending[0]['id']}", json={"approve": True}))
        assert (await task).ok and target.exists()
        assert (await panel.http.post(f"/approvals/{pending[0]['id']}", json={"approve": True})).status_code == 404

    async def test_controls_run_real_tools_and_critical_ones_need_the_typed_word(self, app, panel):
        (app.work / "old.txt").write_text("x")
        listed = await ok(await panel.http.post("/tools/file_list", json={"args": {"path": str(app.work)}}))
        assert listed["ok"] and "old.txt" in listed["content"]
        started = await ok(await panel.http.post("/tools/file_delete", json={"args": {"path": str(app.work / "old.txt")}, "wait_s": 0.2}))
        assert started["done"] is False
        waiting = (await ok(await panel.http.get("/approvals")))["pending"][0]
        assert (await panel.http.post(f"/approvals/{waiting['id']}", json={"approve": True, "confirm": "yes"})).status_code == 403 and (app.work / "old.txt").exists()
        await ok(await panel.http.post(f"/approvals/{waiting['id']}", json={"approve": True, "confirm": waiting["confirm_phrase"]}))
        async with asyncio.timeout(5):
            while (call := await ok(await panel.http.get(f"/calls/{started['call_id']}")))["status"] in ("waiting", "running"):
                await asyncio.sleep(0.02)
        assert call["status"] == "ok" and not (app.work / "old.txt").exists()

    async def test_emergency_stop_and_reset(self, app, panel):
        assert (await ok(await panel.http.post("/estop", json={"text": "test"})))["active"]
        blocked = await ok(await panel.http.post("/tools/file_write", json={"args": {"path": str(app.work / "b.txt"), "content": "x"}}))
        assert not blocked["ok"] and "Emergency stop" in blocked["summary"]
        assert not (await ok(await panel.http.post("/estop/reset")))["active"]

    async def test_rules_per_tool(self, app, panel):
        await ok(await panel.http.put("/tools/web_search/policy", json={"policy": "deny"}))
        assert next(t for t in await ok(await panel.http.get("/tools")) if t["id"] == "web_search")["policy"] == "deny"
        await ok(await panel.http.put("/tools/web_search/policy", json={"policy": "default"}))
        assert app.settings.current.permissions.overrides == {} and (await panel.http.put("/tools/none/policy", json={"policy": "allow"})).status_code == 404


class TestSettings:
    async def test_change_and_refuse(self, app, panel, tmp_path):
        changed = await ok(await panel.http.patch("/settings", json={"voice": {"mode": "wake_word"}, "owner": {"name": "Shourya"}}))
        assert changed["voice"]["mode"] == "wake_word" and app.settings.current.owner.name == "Shourya"
        for patch, words in (({"providers": []}, "cannot be changed here"), ({"nonsense": 1}, "no setting"), ({"voice": {"mode": "loud"}}, "voice.mode"), ({"files": {"roots": [{"path": "/does/not/exist"}]}}, "not a folder")):
            answer = await panel.http.patch("/settings", json=patch)
            assert answer.status_code == 400 and words in answer.json()["error"], answer.text
        await ok(await panel.http.patch("/settings", json={"files": {"roots": [{"path": str(tmp_path), "access": "read"}]}}))
        assert (await ok(await panel.http.get(f"/folders?path={tmp_path}")))["folders"]

    async def test_keys_go_in_and_never_come_out(self, app, panel, fleet):
        await ok(await panel.http.put("/secrets/search:tavily", json={"value": "tvly-very-secret-value"}))
        added = await ok(await panel.http.post("/providers", json={"preset": "openai-compatible" if any(p["preset"] == "openai-compatible" for p in app.models.catalog()["presets"]) else "groq", "key": SECRET, "name": "My cloud", "base_url": f"{fleet.url}/fast/v1"}))
        assert (await panel.http.put("/secrets/provider:gem", json={"value": "xxxxxxxx"})).status_code == 404
        texts = [(await panel.http.get(p)).text for p in ("/settings", "/models", "/boot", "/research", "/audit?limit=500", "/diagnostics", "/actions", "/usage")]
        for text in texts:
            assert SECRET not in text and "tvly-very-secret-value" not in text
        assert (await ok(await panel.http.get("/settings")))["secrets"]["search:tavily"] is True
        await ok(await panel.http.delete(f"/providers/{added['id']}"))
        assert not app.secrets.has(f"provider:{added['id']}")

    async def test_diagnostics_name_no_person_and_no_folder(self, app, panel):
        text = (await panel.http.get("/diagnostics")).text
        assert str(app.work) not in text and '"version": "1.0.0"' in text


class TestModels:
    async def test_everything_the_page_does(self, app, panel, fleet):
        page = await ok(await panel.http.get("/models"))
        assert {m["id"] for m in page["models"]} == {"gem/g1", "fast/f1", "ollama/qwen-test:4b"} and page["roles"]["chat"]["effective"][0] == "gem/g1"
        assert (await ok(await panel.http.post("/models/test", json={"id": "fast/f1"})))["ok"]
        await ok(await panel.http.post("/models/update", json={"id": "fast/f1", "patch": {"temperature": 0.3, "enabled": False}}))
        assert (await panel.http.post("/models/update", json={"id": "fast/f1", "patch": {"nonsense": 1}})).status_code == 400
        new = (await ok(await panel.http.post("/models/replace", json={"id": "fast/f1", "model": "f2"})))["id"]
        assert new == "fast/f2" and app.settings.current.model("fast/f2").temperature == 0.3
        await ok(await panel.http.put("/models/roles", json={"role": "chat", "chain": ["ollama/qwen-test:4b", "gem/g1"]}))
        assert (await ok(await panel.http.get("/models")))["roles"]["chat"]["effective"] == ["ollama/qwen-test:4b", "gem/g1"]
        assert (await panel.http.put("/models/roles", json={"role": "chat", "chain": ["none/x"]})).status_code == 400
        assert [m["id"] for m in await ok(await panel.http.get("/providers/gem/models"))] == ["gem-a"]
        assert (await ok(await panel.http.post("/providers/gem/check")))["ok"]
        await ok(await panel.http.post("/models", json={"provider": "gem", "model": "gem-a", "fields": {"roles": ["chat"]}}))
        await ok(await panel.http.post("/models/remove", json={"id": "gem/gem-a"}))

    async def test_local_models(self, app, panel, fleet):
        assert (await ok(await panel.http.get("/ollama")))["running"]
        async with live(panel) as ws:
            await ws.send(json.dumps({"type": "auth", "token": panel.token}))
            await ok(await panel.http.post("/ollama/pull", json={"name": "tiny:1b"}))
            async with asyncio.timeout(10):
                while (await until(ws, "model.download"))["data"]["status"] != "done":
                    pass
        assert app.settings.current.model("ollama/tiny:1b")
        await ok(await panel.http.post("/ollama/load", json={"name": "ollama/tiny:1b"}))
        await ok(await panel.http.post("/ollama/unload", json={"name": "tiny:1b"}))
        await ok(await panel.http.post("/ollama/delete", json={"name": "tiny:1b"}))
        assert not app.settings.current.model("ollama/tiny:1b")


class TestPages:
    async def test_every_reading_address_answers(self, app, panel):
        """A page that asks for its data must never find a broken address."""
        (app.work / "shop").mkdir()
        (app.work / "shop" / "package.json").write_text('{"name":"shop"}')
        await app.projects.open("shop")
        needs = {"/projects/current/file": "?path=package.json", "/projects/current/diff": None}  # the diff needs a git repository
        checked = 0
        for route in panel.api.routes:
            for item in getattr(route, "routes", None) or getattr(getattr(route, "original_router", None), "routes", None) or [route]:
                path = getattr(item, "path", "")
                path = path.removeprefix("/api")
                if "GET" not in (getattr(item, "methods", None) or ()) or "{" in path or not path or needs.get(path, "") is None:
                    continue
                answer = await panel.http.get(path + needs.get(path, ""))
                assert answer.status_code == 200, (path, answer.text[:300])
                checked += 1
        assert checked >= 30

    async def test_memory_page(self, app, panel):
        row = await ok(await panel.http.post("/memories", json={"kind": "preference", "content": "I like short answers", "tags": ["style"]}))
        await ok(await panel.http.patch(f"/memories/{row['id']}", json={"content": "I like very short answers", "pinned": True}))
        found = await ok(await panel.http.get("/memories?query=short"))
        assert found["memories"][0]["pinned"] and "embedding" not in found["memories"][0] and found["counts"]["preference"] == 1
        assert (await panel.http.post("/memories", json={"kind": "fact", "content": "password is ghp_" + "a1B2" * 9})).status_code == 400
        exported = (await panel.http.get("/memories/export")).json()
        await ok(await panel.http.delete(f"/memories/{row['id']}"))
        assert (await ok(await panel.http.post("/memories/import", json=exported)))["added"] == 1

    async def test_backup_download_and_restore(self, app, panel):
        app.memory.add("fact", "before the backup")
        name = (await ok(await panel.http.post("/backups")))["name"]
        assert (await panel.http.get(f"/backups/{name}")).content[:2] == b"PK"
        app.memory.add("fact", "after the backup")
        await ok(await panel.http.post(f"/backups/{name}/restore"))
        assert [m["content"] for m in app.memory.list("fact")] == ["before the backup"]
        assert (await panel.http.get("/boot")).status_code == 200

    async def test_a_backup_brings_back_no_browser_that_was_signed_out(self, app, panel):
        other = (await ok(await panel.bare.post("/session", json={"code": panel.sessions.new_code(), "label": "lost phone"})))["token"]
        app.db.insert("runs", {"id": "then", "status": "running", "created_at": 1})
        name = (await ok(await panel.http.post("/backups")))["name"]
        panel.sessions.end(other)
        newer = (await ok(await panel.bare.post("/session", json={"code": panel.sessions.new_code(), "label": "new phone"})))["token"]
        await ok(await panel.http.post(f"/backups/{name}/restore"))
        assert panel.sessions.check(other) is None and panel.sessions.check(newer) and panel.sessions.check(panel.token)
        assert app.db.scalar("SELECT status FROM runs WHERE id='then'") == "interrupted"

    async def test_coding_page(self, app, panel):
        root = app.work / "shop"
        root.mkdir()
        (root / "a.py").write_text("x = 1\n")
        (root / ".env").write_text("A=secret-value\n")
        opened = await ok(await panel.http.post("/tools/project_open", json={"args": {"project": str(root)}}))
        assert opened["ok"]
        entries = {e["name"]: e for e in (await ok(await panel.http.get("/projects/current/files")))["entries"]}
        assert entries[".env"]["protected"] and not entries["a.py"]["protected"]
        assert (await ok(await panel.http.get("/projects/current/file?path=a.py")))["text"] == "x = 1\n"
        assert (await panel.http.get("/projects/current/file?path=.env")).status_code == 403
        assert (await panel.http.get("/projects/current/file?path=../../settings.json")).status_code in (400, 403)

    async def test_upload(self, app, panel):
        for expected in ("..notes.txt", "..notes (2).txt"):
            saved = await ok(await panel.http.post("/upload", files={"file": ("..\\..\\..notes.txt" if os.name != "nt" else "..notes.txt", b"hello")}))
            assert saved["name"].endswith(expected) and (app.work / saved["name"]).read_bytes() == b"hello"
        app.settings.update({"files": {"roots": []}})
        assert (await panel.http.post("/upload", files={"file": ("a.txt", b"x")})).status_code == 400

    async def test_unknown_address_and_inner_errors(self, app, panel, monkeypatch):
        assert (await panel.http.get("/nothing")).status_code == 404
        monkeypatch.setattr(app.memory, "counts", lambda: 1 / 0)
        broken = await panel.http.get("/memories")
        assert broken.status_code == 500 and "ZeroDivisionError" in broken.json()["error"] and app.audit.search(kind="error")


class TestSound:
    async def test_the_panel_lends_its_microphone_and_speaker(self, app, panel):
        pushed = []
        app.voice.push = lambda block: pushed.append(block)
        async with live(panel) as ws:
            await ws.send(json.dumps({"type": "auth", "token": panel.token}))
            await ws.send(json.dumps({"type": "audio", "on": True}))
            await ws.send(b"\x01\x00" * 3000)
            async with asyncio.timeout(5):
                while len(pushed) < 2:
                    await asyncio.sleep(0.01)
            assert app.voice.link is not None and pushed[0].shape == (1280,) and pushed[0][0] == 1
            await ws.send(json.dumps({"type": "watch", "on": True}))
            await until(ws, "metrics.sample")
            assert app.monitor.watchers == 1
        async with asyncio.timeout(5):
            while app.monitor.watchers or app.voice.link is not None:
                await asyncio.sleep(0.01)  # closing the panel gives everything back


def test_every_recorded_measurement_has_a_name():
    import re
    from pathlib import Path

    used = {m for p in (Path(__file__).parents[1] / "jarvis").rglob("*.py") for m in re.findall(r'metrics\.(?:record|timer)\(\s*"([^"]+)"', p.read_text(encoding="utf-8"))}
    assert used <= set(CATALOG), used - set(CATALOG)


class TestCommand:
    def run(self, home, *args, timeout=60):
        env = {**os.environ, "JARVIS_SECRETS": "file", "PYTHONUTF8": "1"}
        return subprocess.run([sys.executable, "-m", "jarvis", "--home", str(home), *args], capture_output=True, text=True, encoding="utf-8", timeout=timeout, env=env, check=False)

    def test_start_link_ask_backup_stop(self, tmp_path):
        home = tmp_path / "home"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = {**os.environ, "JARVIS_SECRETS": "file", "PYTHONUTF8": "1"}
        server = subprocess.Popen([sys.executable, "-m", "jarvis", "--home", str(home), "start", "--no-browser", "--port", str(port)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", env=env)
        try:
            for _ in range(200):
                if (home / "runtime.json").exists() and self_check(port):
                    break
                assert server.poll() is None, server.stdout.read()
                time.sleep(0.15)
            assert "Pairing code:" in self.run(home, "link").stdout
            asked = self.run(home, "ask", "what", "time", "is", "it")
            assert asked.returncode == 0 and ":" in asked.stdout, asked.stdout + asked.stderr
            assert "already running" in self.run(home, "start", "--no-browser").stdout
            assert "Saved" in self.run(home, "backup").stdout and list((home / "backups").glob("*.zip"))
            if os.name == "posix":
                assert (home / "runtime.json").stat().st_mode & 0o077 == 0
            assert "JARVIS stopped" in self.run(home, "stop").stdout
            assert server.wait(20) == 0 and not (home / "runtime.json").exists()
            assert "Pairing code" in server.stdout.read() and (home / "logs" / "jarvis.log").exists()
        finally:
            if server.poll() is None:
                server.kill()

    def test_doctor_and_missing_server(self, tmp_path):
        assert "not running" in self.run(tmp_path / "h", "link").stderr
        result = self.run(tmp_path / "h", "doctor", timeout=120)
        assert "Python" in result.stdout and "Ollama" in result.stdout and "Traceback" not in result.stderr, result.stderr


def self_check(port):
    try:
        return httpx.get(f"http://127.0.0.1:{port}/api/hello", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False
