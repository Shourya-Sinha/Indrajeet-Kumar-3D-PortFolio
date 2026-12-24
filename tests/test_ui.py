"""The control panel as the owner uses it: a real browser, the real server and mock models.

Needs the built panel (cd ui && npm ci && npm run build) and a browser.
"""

import asyncio
import re
import socket
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn

from jarvis.api.server import WEB, create_app
from jarvis.desktop.types import Rect

from .fake_desktop import FakeDesktop
from .test_coding import CART, CART_TEST
from .test_coding import TestChanges as _Changes
from .test_research import _browser, web  # noqa: F401 - a fixture
from .test_seclab import VULNERABLE

ROOT = Path(__file__).parents[1]
AXE = ROOT / "ui" / "node_modules" / "axe-core" / "axe.min.js"
pytestmark = [
    pytest.mark.skipif(not (WEB / "index.html").is_file(), reason="needs the built control panel: cd ui && npm ci && npm run build"),
    pytest.mark.skipif(_browser() is None, reason="needs Edge, Chrome or JARVIS_TEST_BROWSER=<program>"),
]
PAGES = ("command", "models", "desktop", "coding", "security", "research", "memory", "automation", "logs", "settings", "settings/voice", "settings/files", "settings/permissions", "settings/desktop", "settings/research", "settings/speed", "settings/panel")


async def serve(app, port):
    api = create_app(app, manage=False)
    server = uvicorn.Server(uvicorn.Config(api, "127.0.0.1", port, log_level="critical", access_log=False, timeout_graceful_shutdown=5))
    task = asyncio.create_task(server.serve())
    async with asyncio.timeout(15):
        while not server.started:
            assert not task.done(), f"the server did not start on port {port}"
            await asyncio.sleep(0.01)
    return api, server, task


async def end(server, task):
    server.should_exit = True
    async with asyncio.timeout(20):
        await task


@pytest.fixture
async def ui(app, fleet):
    """An open, paired control panel. Every error in the browser's console fails the test, and so does every request that
    the server refuses, unless the test expects it: `expected` holds patterns such as "400 /workflows"."""
    from playwright.async_api import async_playwright

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    api, server, task = await serve(app, port)
    app.settings.update({"routing": {"private_data_to_cloud": "allow"}})
    exe = _browser()
    options = {"executable_path": exe, "args": ["--no-sandbox"]} if exe else {"channel": "chrome" if not (Path("C:/") / "Program Files (x86)/Microsoft/Edge/Application/msedge.exe").exists() else "msedge"}
    async with async_playwright() as p:
        browser = await p.chromium.launch(**options)
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, bypass_csp=False, locale="en-IN")
        page = await context.new_page()
        page.set_default_timeout(10_000)
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(f"error: {e}"))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text and "WebSocket" not in m.text else None)
        refused: list[str] = []
        expected: list[str] = []
        page.on("response", lambda r: refused.append(f"{r.status} {r.url.split('/api', 1)[-1]}") if r.status >= 400 else None)
        base = f"http://127.0.0.1:{port}"
        await page.goto(f"{base}/#pair={api.state.sessions.new_code()}")
        await page.wait_for_selector(".frame")
        yield SimpleNamespace(page=page, base=base, port=port, api=api, server=server, task=task, browser=browser, errors=errors, expected=expected, go=lambda name: page.goto(f"{base}/#/{name}"))
        async with asyncio.timeout(30):
            await browser.close()
    await end(server, task)
    assert not errors, errors
    assert not (surprise := [r for r in refused if not any(re.search(p, r) for p in expected)]), surprise


async def loaded(page):
    async with asyncio.timeout(15):
        while await page.get_by_text("Loading…", exact=True).count():
            await asyncio.sleep(0.05)


async def ask(page, text):
    await page.get_by_label("Your request").fill(text)
    await page.get_by_label("Your request").press("Enter")


@pytest.fixture
async def shop(app):
    root = app.work / "shop-api"
    for name, text in {"shop/__init__.py": "", "shop/cart.py": CART, "shop/app.py": VULNERABLE, "tests/test_cart.py": CART_TEST, "conftest.py": "", "requirements.txt": "flask==2.0.0\npytest\n", ".env": "SHOP_PASSWORD=hunter2-very-private\n", ".gitignore": ".env\n__pycache__/\n"}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    for command in (["init", "-q", "-b", "main"], ["config", "user.name", "T"], ["config", "user.email", "t@example.com"], ["add", "-A"], ["commit", "-q", "-m", "First version"]):
        subprocess.run(["git", *command], cwd=root, check=True)
    app.settings.update({"security_lab": {"use_osv": False}})
    await app.projects.open("shop-api")
    return root


class TestPairing:
    async def test_wrong_code_then_right_code(self, ui, app):
        context = await ui.browser.new_context()
        page = await context.new_page()
        await page.goto(ui.base)
        await page.get_by_label("Pairing code").fill("AAAA-BBBB")
        await page.get_by_role("button", name="Pair").click()
        await page.get_by_text("This code is wrong or used up").wait_for()
        await page.get_by_label("Pairing code").fill(ui.api.state.sessions.new_code().lower())
        await page.keyboard.press("Enter")
        await page.get_by_role("heading", name="What should I do").wait_for()
        assert "pair=" not in page.url
        await context.close()

    async def test_unpairing_leads_back_to_the_gate(self, ui, app):
        ui.expected.append("^401 ")
        app.db.execute("DELETE FROM sessions")
        await ui.go("memory")
        await ui.page.get_by_role("heading", name="Pair this browser").wait_for()


class TestCommandCenter:
    async def test_question_steps_answer_and_model(self, ui, app, fleet):
        (app.work / "plan.txt").write_text("Launch on Monday")
        fleet.scripts["g1"] = [{"text": "Let me look. ", "tool": "file_read", "args": {"path": "plan.txt"}}, {"text": "The launch is on **Monday**.\n\n- one\n- two"}]
        await ask(ui.page, "summarize the file plan.txt")
        trace = ui.page.locator("article.trace").last
        await trace.get_by_text("Monday", exact=True).wait_for()
        assert await trace.locator("strong", has_text="Monday").count() == 1 and await trace.locator("li", has_text="two").count() == 1
        assert await trace.locator(".node.ok").count() == 1 and "Gem One" in await trace.locator("footer").inner_text() and "cloud" in await trace.locator("footer").inner_text()
        await trace.locator("button.step").click()
        await trace.get_by_text("Launch on Monday").wait_for()  # the real result of the step

    async def test_a_hindi_command_runs_and_is_shown_in_hindi(self, ui):
        await ask(ui.page, "किस फ़ाइल में बजट लिखा है")
        trace = ui.page.locator("article.trace").last
        await trace.get_by_text("किस फ़ाइल में बजट लिखा है").wait_for()
        await trace.locator(".node").first.wait_for()  # a direct command: no model was asked

    async def test_a_request_already_running_when_the_page_opens_shows_its_answer(self, ui, app, fleet):
        fleet.scripts["g1"] = [{"text": "word " * 200, "slow": 0.05}]
        run = app.orchestrator.submit("tell me a long story")
        await asyncio.sleep(1.5)  # some words have arrived
        page2 = await ui.browser.new_page()
        await page2.goto(f"{ui.base}/#pair={ui.api.state.sessions.new_code()}")
        await page2.locator(".answer", has_text="word word").wait_for(timeout=15_000)
        await page2.close()
        app.orchestrator.cancel(run.id)

    async def test_answer_appears_while_it_is_written_and_can_be_stopped(self, ui, fleet):
        fleet.scripts["g1"] = [{"text": "word " * 200, "slow": 0.03}]
        await ask(ui.page, "tell me a long story")
        trace = ui.page.locator("article.trace").last
        await trace.locator(".answer", has_text="word word").wait_for()
        await trace.get_by_role("button", name="Stop").click()
        await trace.get_by_text("Stopped.").wait_for()

    async def test_nothing_in_an_answer_becomes_html(self, ui, fleet):
        """A model may repeat what an attacker wrote."""
        fleet.scripts["g1"] = [{"text": "<img src=x onerror=\"document.title='owned'\"> <script>document.title='owned'</script> [click](javascript:document.title='owned') [ok](https://example.com/a) <b>bold</b>"}]
        await ask(ui.page, "tell me a joke <img src=x onerror=alert(1)>")
        trace = ui.page.locator("article.trace").last
        await trace.get_by_role("link", name="ok").wait_for()
        assert await trace.locator("img, script, .answer b").count() == 0 and await trace.locator("a").count() == 1 and await ui.page.title() == "JARVIS Control Center"
        assert "<script>" in await trace.locator(".answer").inner_text()

    async def test_conversation_survives_a_reload(self, ui, fleet):
        fleet.scripts["g1"] = [{"text": "Blue is calm."}]
        await ask(ui.page, "tell me something about blue")
        await ui.page.get_by_text("Blue is calm.").wait_for()
        await ui.page.reload()
        await ui.page.get_by_text("Blue is calm.").wait_for()
        await ui.page.get_by_role("button", name="New").click()
        await ui.page.get_by_role("heading", name="What should I do").wait_for()
        await ui.page.get_by_role("button", name="History").click()
        await ui.page.get_by_role("textbox", name="Search").fill("calm")
        await ui.page.locator(".drawer .step", has_text="something about blue").click()
        await ui.page.locator("article.trace", has_text="Blue is calm.").wait_for()

    async def test_deleting_a_conversation_asks_first(self, ui, app, fleet):
        await ask(ui.page, "Tell me about tea")
        await ui.page.locator(".trace", has_text="hello from g1").wait_for()
        await ui.page.get_by_role("button", name="History").click()
        delete = ui.page.get_by_role("button", name="Delete Tell me about tea")
        await delete.click()
        await ui.page.get_by_role("dialog").get_by_role("button", name="Keep it").click()
        assert app.db.scalar("SELECT count(*) FROM conversations") == 1
        await delete.click()
        await ui.page.get_by_role("dialog").get_by_role("button", name="Delete it").click()
        await delete.wait_for(state="detached")
        assert not app.db.scalar("SELECT count(*) FROM messages") and "tea" not in str(app.db.query("SELECT text FROM runs"))

    async def test_side_panels_can_be_arranged(self, ui, app):
        await ui.page.get_by_role("button", name="Panels", exact=True).click()
        dialog = ui.page.get_by_role("dialog")
        await dialog.get_by_label("This computer").uncheck()
        await dialog.get_by_label("Open security findings").check()
        await dialog.get_by_role("button", name="Save").click()
        await ui.page.locator(".side h2", has_text="Open security findings").wait_for()
        assert await ui.page.locator(".side h2", has_text="This computer").count() == 0
        await ui.page.reload()
        await ui.page.locator(".side h2", has_text="Open security findings").wait_for()

    async def test_connection_comes_back(self, ui, app, fleet):
        await end(ui.server, ui.task)
        await ui.page.get_by_text("Connection lost").wait_for()
        ui.api, ui.server, ui.task = await serve(app, ui.port)
        await ui.page.get_by_text("Connection lost").wait_for(state="detached", timeout=20_000)
        fleet.scripts["g1"] = [{"text": "Back again."}]
        await ask(ui.page, "tell me if you are there")
        await ui.page.get_by_text("Back again.").wait_for()
        ui.server.should_exit = True


class TestApprovals:
    async def test_the_owner_sees_the_change_and_decides(self, ui, app):
        run = {"args": {"path": str(app.work / "list.txt"), "content": "Milk\nTea\n"}}
        app.orchestrator._app = app
        for decision, exists in (("Decline", False), ("Allow once", True)):
            from jarvis.security.permissions import Requester

            task = asyncio.create_task(app.executor.execute("file_write", run["args"], Requester("agent:file", "text", "run_ui")))
            card = ui.page.get_by_role("alertdialog")
            await card.get_by_text("+Milk").wait_for()
            assert "Create list.txt" in await card.inner_text() and "list.txt" in await card.locator("pre").first.inner_text()
            await card.get_by_role("button", name=decision, exact=True).click()
            assert (await task).ok is exists and (app.work / "list.txt").exists() is exists
            await card.wait_for(state="detached")

    async def test_a_critical_action_needs_the_typed_word(self, ui, app):
        from jarvis.security.permissions import Requester

        (app.work / "old.txt").write_text("x")
        task = asyncio.create_task(app.executor.execute("file_delete", {"path": str(app.work / "old.txt")}, Requester("agent:file", "text", "run_ui")))
        card = ui.page.get_by_role("alertdialog")
        button = card.get_by_role("button", name="Do it")
        await button.wait_for()
        assert await button.is_disabled()
        word = await card.locator("label b").inner_text()
        await card.locator("label input").fill(word)
        await button.click()
        assert (await task).ok and not (app.work / "old.txt").exists()

    async def test_emergency_stop(self, ui, app):
        await ui.page.get_by_role("button", name="Emergency stop").click()
        await ui.page.get_by_text("Emergency stop is on").wait_for()
        assert app.estop.active
        await ui.page.get_by_role("button", name="Reset the stop").click()
        await ui.page.get_by_role("button", name="Emergency stop").wait_for()
        assert not app.estop.active


class TestPages:
    async def test_all_pages_open_and_nothing_sticks_out(self, ui, app, shop):
        await app.executor.execute("reminder_set", {"text": "Call the bank", "when": "tomorrow 11:00"}, app.owner())
        app.memory.add("fact", "A very long word: " + "x" * 200)
        for width in (1440, 1024, 820, 390):
            await ui.page.set_viewport_size({"width": width, "height": 860})
            for name in PAGES:
                await ui.go(name)
                await ui.page.wait_for_selector("main h1, main .start h1, main .trace")
                await loaded(ui.page)
                wide = await ui.page.evaluate("[document.documentElement.scrollWidth, innerWidth]")
                assert wide[0] <= wide[1], (name, width, wide)

    @pytest.mark.skipif(not AXE.is_file(), reason="needs axe-core: cd ui && npm ci")
    async def test_accessibility(self, ui, app, shop):
        """Names for all controls, enough contrast, correct roles, on every page."""
        context = await ui.browser.new_context(viewport={"width": 1440, "height": 900}, bypass_csp=True)
        page = await context.new_page()
        await page.goto(f"{ui.base}/#pair={ui.api.state.sessions.new_code()}")
        await page.wait_for_selector(".frame")
        found = []
        for name in PAGES:
            await page.goto(f"{ui.base}/#/{name}")
            await page.wait_for_selector("main h1, main .trace")
            await loaded(page)
            await page.add_script_tag(path=str(AXE))
            result = await page.evaluate("axe.run(document, {runOnly: ['wcag2a', 'wcag2aa']})")
            found += [f"{name}: {v['id']} {v['help']}: {v['nodes'][0]['html'][:160]} ({len(v['nodes'])})" for v in result["violations"]]
        await context.close()
        assert not found, "\n".join(found)

    async def test_dialogs_close_with_escape_and_keep_the_focus(self, ui):
        await ui.go("memory")
        await ui.page.get_by_role("button", name="Remember something").click()
        await ui.page.get_by_role("dialog").wait_for()
        assert await ui.page.evaluate("document.activeElement.tagName") == "TEXTAREA"
        await ui.page.keyboard.press("Escape")
        await ui.page.get_by_role("dialog").wait_for(state="detached")


class TestModelsPage:
    async def test_add_a_provider_test_it_and_change_the_order(self, ui, app, fleet):
        await ui.go("models")
        await ui.page.get_by_role("tab", name=re.compile("Providers")).click()
        await ui.page.get_by_role("button", name="Add a provider").click()
        dialog = ui.page.get_by_role("dialog")
        await dialog.get_by_role("button", name=re.compile("Other OpenAI-compatible")).click()
        await dialog.get_by_label("API key").fill("good-key-123456")
        assert await dialog.get_by_label("API key").get_attribute("type") == "password"
        await dialog.get_by_label("Address of the API").fill(f"{fleet.url}/extra/v1")
        await dialog.get_by_label("Name").fill("Extra")
        await dialog.get_by_role("button", name="Add", exact=True).click()
        await dialog.wait_for(state="detached")
        panel = ui.page.locator(".panel", has=ui.page.get_by_role("heading", name="Extra"))
        await panel.get_by_role("button", name="Check").click()
        await panel.get_by_text(re.compile("Reached in")).wait_for()
        await panel.get_by_role("button", name="Add a model").click()
        await ui.page.get_by_role("dialog").get_by_role("button", name=re.compile("alpha")).click()
        await ui.page.get_by_role("tab", name=re.compile("Models")).click()
        row = ui.page.locator("tr", has_text="alpha")
        await row.get_by_role("button", name="Test").click()
        await row.get_by_text(re.compile("Works: first word")).wait_for()
        assert "good-key-123456" not in await ui.page.content() and app.settings.current.model("extra/alpha")

    async def test_a_first_start_without_a_model_says_so(self, ui, app):
        app.settings.update({"models": []})
        await ui.go("models")
        await ui.page.get_by_text("No model is set up. Add a provider").wait_for()

    async def test_local_only(self, ui, app):
        await ui.go("models")
        await ui.page.get_by_label("Only models on this computer").check()
        await ui.page.get_by_text("Local", exact=False).first.wait_for()
        async with asyncio.timeout(5):
            while not app.settings.current.routing.local_only:
                await asyncio.sleep(0.02)

    async def test_edit_and_download(self, ui, app, fleet):
        await ui.go("models")
        await ui.page.get_by_role("button", name="Edit Gem One").click()
        dialog = ui.page.get_by_role("dialog")
        await dialog.get_by_label("Temperature").fill("0.4")
        await dialog.get_by_role("button", name="Save").click()
        await dialog.wait_for(state="detached")
        assert app.settings.current.model("gem/g1").temperature == 0.4
        await ui.page.get_by_role("tab", name="On this computer").click()
        await ui.page.get_by_label("Model name").fill("tiny:1b")
        await ui.page.get_by_role("button", name="Get", exact=True).click()
        await ui.page.locator("td", has_text="tiny:1b").wait_for()


class TestLabs:
    async def test_change_tests_and_files(self, ui, app, shop):
        change = app.changes.propose(app.projects.current(), **{k: _Changes.FIX[k] for k in ("title", "explanation", "files")})
        await ui.go("coding")
        await ui.page.get_by_text("Treat the discount as a percentage").wait_for()
        await ui.page.get_by_role("button", name="Apply to the files").click()
        await ui.page.get_by_role("button", name="Show").click()
        await ui.page.get_by_role("button", name="Undo").wait_for()
        assert "(100 - discount)" in (shop / "shop/cart.py").read_text() and app.changes.get(change["id"])["status"] == "applied"
        await ui.page.get_by_role("tab", name="Tests").click()
        await ui.page.get_by_role("button", name="Run tests").click()
        await ui.page.locator("td", has_text="passed").first.wait_for(timeout=30_000)
        assert await ui.page.get_by_role("button", name=".env", exact=True).is_disabled()
        await ui.page.get_by_role("button", name="shop", exact=True).click()
        await ui.page.get_by_role("button", name="cart.py").click()
        await ui.page.locator(".code", has_text="class CartService").wait_for()

    async def test_search_and_another_project(self, ui, app, shop):
        (app.work / "notes-app").mkdir()
        (app.work / "notes-app" / "package.json").write_text('{"name": "notes-app", "dependencies": {"express": "4"}}')
        await ui.go("coding")
        await ui.page.get_by_label("Search code").fill("CartService")
        await ui.page.get_by_label("Search code").press("Enter")
        await ui.page.locator(".tree button", has_text="class CartService").first.click()
        await ui.page.locator(".code", has_text="class CartService").wait_for()
        await ui.page.get_by_role("button", name="Other project").click()
        dialog = ui.page.get_by_role("dialog")
        await dialog.get_by_label("Project").fill("nothing like that")
        await dialog.get_by_label("Project").press("Enter")
        await ui.page.locator(".toast", has_text="fits no project").wait_for()
        await dialog.get_by_label("Project").fill("notes-app")
        await dialog.get_by_label("Project").press("Enter")
        await ui.page.get_by_role("heading", name="notes-app").wait_for()
        await ui.page.get_by_text("Express", exact=True).wait_for()

    async def test_git(self, ui, app, shop):
        (shop / "shop/orders.py").write_text("import os\n\n\ndef run(name):\n    os.system('echo ' + name)\n")
        await ui.go("coding")
        await ui.page.get_by_role("tab", name="Git (1)").click()
        await ui.page.get_by_role("button", name="Find suspicious places").click()
        await ui.page.locator("pre.out", has_text="shop/orders.py:5").wait_for()
        commit = ui.page.get_by_role("button", name="Commit 1 file")
        assert await commit.is_disabled()
        await ui.page.get_by_label("Message").fill("Add orders")
        await commit.click()
        await ui.page.get_by_text("Everything is committed.").wait_for()
        await ui.page.locator("pre.out", has_text="Add orders").wait_for()
        (shop / "server.pem").write_text("private")
        await ui.page.get_by_role("button", name="Refresh").click()
        await ui.page.get_by_label("Message").fill("Add a key")
        await commit.click()
        await ui.page.locator(".toast", has_text="protected file").wait_for()

    async def test_scan_judge_and_report(self, ui, app, shop):
        await ui.go("security")
        await ui.page.get_by_role("button", name="Start the scan").click()
        await ui.page.locator("tr", has_text="SQL").first.wait_for(timeout=40_000)
        await ui.page.locator("tr", has_text="SQL").first.click()
        dialog = ui.page.get_by_role("dialog")
        assert await dialog.get_by_role("button", name="False alarm").is_disabled()
        await dialog.get_by_label("Your note").fill("Only used on my own computer.")
        await dialog.get_by_role("button", name="False alarm").click()
        await dialog.wait_for(state="detached")
        assert any(f["status"] == "false_positive" for f in app.security.findings(status="all"))
        async with ui.page.expect_download() as saved:
            await ui.page.get_by_role("button", name="Report").click()
        assert "Security report" in Path(await (await saved.value).path()).read_text(encoding="utf-8")


    async def test_single_checks(self, ui, app, web):  # noqa: F811
        (app.work / "mail").mkdir()
        (app.work / "mail" / "a.txt").write_text("hello")
        await ui.go("security")
        await ui.page.get_by_role("tab", name="Single checks").click()
        await ui.page.get_by_role("button", name="Which programs listen").click()
        await ui.page.locator(".note", has_text="ports are open on this computer").wait_for(timeout=30_000)
        await ui.page.get_by_label("Path").fill(str(app.work / "mail"))
        await ui.page.get_by_label("Path").press("Enter")
        await ui.page.locator(".note", has_text="found nothing in mail").wait_for(timeout=60_000)
        await ui.page.get_by_label("Path").fill("/somewhere/else")
        await ui.page.get_by_label("Path").press("Enter")
        await ui.page.locator(".note.bad", has_text="outside the folders you authorized").wait_for()
        await ui.page.get_by_label("Address").fill(web["base"])
        await ui.page.get_by_label("Address").press("Enter")
        await ui.page.locator(".note", has_text="127.0.0.1: ").wait_for(timeout=30_000)

    async def test_a_scope_is_created_and_ended(self, ui, app):
        await ui.go("security")
        await ui.page.get_by_role("tab", name="Scope").click()
        await ui.page.get_by_role("checkbox", name="Allow active tests").check()
        await ui.page.get_by_label("Hosts, addresses or networks").fill("shop.example.com")
        sentence = ui.page.get_by_label("Type this sentence to confirm")
        await sentence.fill("yes")
        create = ui.page.get_by_role("button", name="Create the scope")
        await create.click()
        await ui.page.locator(".toast.bad").first.wait_for()
        assert not app.security.scopes()
        await sentence.fill(await ui.page.locator("label b.strong").inner_text())
        await create.click()
        await ui.page.get_by_role("button", name="End", exact=True).click()
        await ui.page.get_by_text("ended by you").wait_for()
        assert not [s for s in app.security.scopes() if s["active"]]


class TestDesktopPage:
    async def test_windows_programs_and_the_screen(self, ui, app, fleet):
        """On a simulated screen; the page itself, the server and the checks are the real ones."""
        screen = app.desktop._backend = FakeDesktop()
        screen.window("Vault - KeePassXC", "KeePassXC.exe", Rect(0, 0, 200, 200))
        letter = screen.window("Letter - Notepad", "notepad.exe")
        fleet.scripts["g1"] = [{"text": "A letter to the bank."}]
        await ui.go("desktop")
        row = ui.page.locator(".list > div", has_text="Letter - Notepad")
        await row.get_by_role("button", name="Minimize").click()
        await row.get_by_role("button", name="Restore").click()
        await row.get_by_role("button", name="Minimize").wait_for()
        assert screen._by(letter.handle).state == "normal"
        await ui.page.get_by_role("button", name="Screenshot").click()
        await ui.page.locator("figure img").first.wait_for()
        await ui.page.get_by_label("Question about the screen").fill("What is this?")
        await ui.page.get_by_label("Question about the screen").press("Enter")
        await ui.page.locator(".note", has_text="A letter to the bank.").wait_for()
        await ui.page.locator(".list > div", has_text="Vault").get_by_role("button", name="Show").click()
        await ui.page.locator(".toast", has_text="hands-off list").wait_for()
        await row.get_by_role("button", name="Close").click()
        await row.wait_for(state="detached")


class TestResearchPage:
    async def test_search_and_keys(self, ui, app, web):  # noqa: F811
        await ui.go("research")
        await ui.page.get_by_text("searches Wikipedia only").wait_for()
        await ui.page.get_by_label("Search the web").fill("assam tea")
        await ui.page.get_by_label("Search the web").press("Enter")
        await ui.page.get_by_role("link", name="Assam tea").wait_for()
        await ui.page.locator(".row.top", has_text="Tavily").get_by_role("button", name="Enter key").click()
        await ui.page.get_by_label("API key").fill("tvly-secret-value-1")
        await ui.page.get_by_role("dialog").get_by_role("button", name="Save").click()
        await ui.page.get_by_role("dialog").wait_for(state="detached")
        await ui.page.get_by_label("Search the web").press("Enter")
        await ui.page.get_by_role("link", name="Tea board").wait_for()
        assert web["tavily"] == "Bearer tvly-secret-value-1" and "tvly-secret" not in await ui.page.content()
        await ui.page.get_by_role("button", name="Remove key").click()
        await ui.page.get_by_text("searches Wikipedia only").wait_for()
        assert not app.secrets.has("search:tavily")


class TestKeeping:
    async def test_backup_restore_export_and_import(self, ui, app, tmp_path):
        app.memory.add("fact", "I drink tea at four")
        await ui.go("memory")
        await ui.page.get_by_role("tab", name="Backup and retention").click()
        async with ui.page.expect_download() as saved:
            await ui.page.get_by_role("button", name="Export").click()
        await (await saved.value).save_as(tmp_path / "memory.json")
        assert "tea at four" in (tmp_path / "memory.json").read_text(encoding="utf-8")
        await ui.page.get_by_role("button", name="Back up now").click()
        async with ui.page.expect_download() as saved:
            await ui.page.get_by_role("button", name="Save as").click()
        assert Path(await (await saved.value).path()).read_bytes()[:2] == b"PK"
        app.memory.clear("fact")
        await ui.page.locator("input[type=file]").set_input_files(tmp_path / "memory.json")
        await ui.page.locator(".toast", has_text="1 memory added").wait_for()
        (tmp_path / "other.json").write_text("not json")
        await ui.page.locator("input[type=file]").set_input_files(tmp_path / "other.json")
        await ui.page.locator(".toast", has_text="not an export of JARVIS").wait_for()
        app.memory.add("fact", "Written after the backup")
        await ui.page.get_by_role("button", name="Restore").click()
        await ui.page.get_by_role("dialog").get_by_role("button", name="Restore").click()
        await ui.page.locator(".list", has_text="I drink tea at four").wait_for()  # the page was loaded again, still paired
        assert [m["content"] for m in app.memory.list("fact")] == ["I drink tea at four"]

    async def test_reminders(self, ui, app):
        await ui.go("automation")
        await ui.page.get_by_role("tab", name="Reminders").click()
        await ui.page.get_by_label("What").fill("Call home")
        await ui.page.get_by_label("When", exact=False).first.fill("whenever you like")
        await ui.page.get_by_role("button", name="Remind me").click()
        await ui.page.locator(".toast", has_text="not a time JARVIS understands").wait_for()
        await ui.page.get_by_label("When", exact=False).first.fill("kal subah 9 baje")
        await ui.page.get_by_role("button", name="Remind me").click()
        row = ui.page.locator(".list > div", has_text="Call home")
        await row.get_by_text("tomorrow at 09:00").wait_for()
        await row.get_by_role("button", name="Delete").click()
        await row.wait_for(state="detached")
        assert not app.automation.list()

    async def test_speech_downloads_show_their_progress_and_can_be_stopped(self, ui, app, monkeypatch):
        models = app.voice.models
        go_on = asyncio.Event()

        async def fetch(size, progress):
            progress(40, 100)
            await go_on.wait()
            folder = models.folder / "stt" / size
            folder.mkdir(parents=True)
            for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt"):
                (folder / name).write_text("{}")

        monkeypatch.setattr(models, "_stt", fetch)
        await ui.go("settings/voice")
        row = ui.page.locator(".list > div", has_text="Whisper tiny")
        await row.get_by_role("button", name="Get").click()
        await ui.page.get_by_text("40 B of 100 B").wait_for()
        await ui.page.get_by_role("button", name="Stop the download").click()
        await ui.page.get_by_text("Start it again to continue").first.wait_for()
        go_on.set()
        await row.get_by_role("button", name="Get").click()
        await row.get_by_text("installed").wait_for()
        await row.get_by_role("button", name="Delete Whisper tiny").click()
        await row.get_by_role("button", name="Get").wait_for()

    async def test_memory(self, ui, app):
        await ui.go("memory")
        await ui.page.get_by_role("button", name="Remember something").click()
        await ui.page.get_by_label("What", exact=False).first.fill("I drink tea at four")
        await ui.page.get_by_role("dialog").get_by_role("button", name="Save").click()
        row = ui.page.locator(".list > div", has_text="I drink tea at four")
        await row.get_by_role("button", name="Always use it").click()
        await row.get_by_text("always used").wait_for()
        await row.get_by_role("button", name="Forget").click()
        await row.wait_for(state="detached")
        assert not app.memory.list("preference")

    async def test_workflow_form(self, ui, app):
        await ui.go("automation")
        await ui.page.get_by_role("button", name="New workflow").click()
        dialog = ui.page.get_by_role("dialog")
        await dialog.get_by_label("Name", exact=True).fill("Tea time")
        await dialog.get_by_label("Action").select_option(label="Show a notice")
        await dialog.get_by_label("Text").fill("Tea is ready")
        await dialog.get_by_role("button", name="Save").click()
        await dialog.wait_for(state="detached")
        await ui.page.get_by_role("button", name="Run now").click()
        await ui.page.locator(".toast", has_text="Tea is ready").wait_for()
        assert app.automation.runs()[0]["status"] == "done"

    async def test_the_permissions_section_of_settings_offers_its_controls(self, ui):
        await ui.go("settings/permissions")
        await ui.page.get_by_text("What JARVIS may do by itself").wait_for()
        assert await ui.page.get_by_role("button", name="Withdraw all permissions now").count() == 1
        assert await ui.page.get_by_text("Minutes an allowance lasts").count() == 1

    async def test_settings_are_kept(self, ui, app, tmp_path):
        await ui.go("settings")
        await ui.page.get_by_label("Your name").fill("Shourya")
        await ui.page.get_by_label("Your name").press("Enter")
        await ui.go("settings/permissions")
        await ui.page.get_by_label("Rule for Search the web").select_option(label="Never")
        await ui.go("settings/panel")
        await ui.page.get_by_role("checkbox", name="Compact view").check()
        await ui.page.locator(".frame.compact").wait_for()
        async with asyncio.timeout(5):
            while app.settings.current.owner.name != "Shourya" or app.settings.current.permissions.overrides != {"web_search": "deny"}:
                await asyncio.sleep(0.02)

    async def test_choosing_a_folder(self, ui, app, tmp_path):
        (tmp_path / "music").mkdir()
        await ui.go("settings/files")
        await ui.page.get_by_label("Rights").select_option(label="only read")
        await ui.page.get_by_role("button", name="Add a folder").click()
        dialog = ui.page.get_by_role("dialog")
        await dialog.get_by_role("button", name="Home").click()  # on Windows it begins with the drives
        await dialog.get_by_role("button", name="Allow this folder").click()
        await dialog.wait_for(state="detached")
        assert [r.access for r in app.settings.current.files.roots] == ["read", "read"]
