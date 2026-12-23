"""Desktop control rules, on a simulated screen."""

import asyncio
import os
import time
from pathlib import Path

import pytest

from jarvis.desktop.apps import locate
from jarvis.desktop.service import UI_TITLE, fold, parse_keys
from jarvis.desktop.types import DesktopError, Line, Rect
from jarvis.security.levels import Level
from jarvis.security.permissions import Requester

from .fake_desktop import FakeDesktop

WHO = Requester("agent:desktop", run_id="run_1")


@pytest.fixture
def screen(app):
    fake = FakeDesktop()
    app.desktop._backend = fake
    app.settings.update({"desktop": {"move_duration_s": 0.02}})
    return fake


async def use(app, tool, who=WHO, **args):
    return await app.executor.execute(tool, args, who, scratch=who_scratch.setdefault(id(app), {}))


who_scratch: dict = {}


def notepad(screen):
    window = screen.window("Untitled - Notepad", "notepad.exe")
    screen.add(window, "menu item", "File", 110, 110)
    field = screen.add(window, "text field", "Text editor", 110, 150, 700, 400)
    screen.add(window, "button", "Save", 700, 640)
    screen.focus_on = field
    return window, field


class TestClicking:
    async def test_by_name(self, app, screen):
        _, _ = notepad(screen)
        hits = []
        screen.on_click = lambda e: hits.append(e.name)
        result = await use(app, "ui_click", name="save")
        assert result.ok and hits == ["Save"] and not screen.held

    async def test_same_name_twice_is_never_a_guess(self, app, screen):
        window, _ = notepad(screen)
        screen.add(window, "button", "Save", 300, 640)
        result = await use(app, "ui_click", name="Save")
        assert not result.ok and "2 controls match" in result.summary and screen.clicks == 0
        again = await use(app, "ui_click", ref="e2")  # the refs in that message work
        assert again.ok and screen.clicks == 1

    async def test_position_is_looked_up_again_right_before_the_click(self, app, screen):
        window, _ = notepad(screen)
        save = screen.controls[window.handle][2]
        snap = await app.desktop.run(app.desktop.read)
        save.rect = Rect(200, 600, 280, 624)  # the window layout changed after it was read
        ref = next(e.ref for e in snap.elements if e.name == "Save")
        await use(app, "ui_click", ref=ref)
        assert screen.log[0][2:] == save.rect.center

    async def test_control_that_disappeared(self, app, screen):
        window, _ = notepad(screen)
        await app.desktop.run(app.desktop.read)
        del screen.controls[window.handle][2]
        result = await use(app, "ui_click", ref="e3")
        assert not result.ok and "no longer there" in result.summary and screen.clicks == 0

    async def test_old_view_is_refused(self, app, screen):
        notepad(screen)
        snap = await app.desktop.run(app.desktop.read)
        snap.at -= 60
        result = await use(app, "ui_click", ref="e3")
        assert "s old" in result.summary and screen.clicks == 0

    async def test_stale_coordinates_are_refused(self, app, screen):
        window, _ = notepad(screen)
        await app.desktop.run(app.desktop.read)
        assert (await use(app, "mouse", action="click", x=740, y=650)).ok
        screen.marks[window.handle] = 200
        screen.controls[window.handle].clear()
        await asyncio.sleep(0)
        result = await use(app, "mouse", action="click", x=740, y=160)
        assert not result.ok and "changed since" in result.summary and screen.clicks == 1

    async def test_another_window_in_front_of_the_spot(self, app, screen):
        notepad(screen)
        screen.window("Surprise", "ad.exe", Rect(650, 600, 900, 700))
        screen.refuse_focus = True
        result = await use(app, "ui_click", name="Save", window="notepad")
        assert not result.ok and screen.clicks == 0

    async def test_something_pops_up_while_the_pointer_moves(self, app, screen):
        notepad(screen)

        def popup(x, y):
            screen.on_move = lambda x, y: None
            screen.window("Allow access?", "other.exe", Rect(650, 600, 900, 700))

        screen.on_move = popup
        result = await use(app, "ui_click", name="Save")
        assert not result.ok and "in front of that spot" in result.summary and screen.clicks == 0

    async def test_irreversible_names_ask_first(self, app, screen, approve):
        window, _ = notepad(screen)
        screen.add(window, "button", "Delete account", 300, 640, 120)
        approve(False)
        result = await use(app, "ui_click", name="Delete account")
        assert not result.ok and screen.clicks == 0
        assert "may not be reversible" in app.db.one("SELECT reason FROM approvals")["reason"]

    async def test_text_recognition_when_a_program_exposes_nothing(self, app, screen):
        window = screen.window("Old Game", "game.exe")
        screen.painted[window.handle] = [Line([("New", Rect(10, 10, 40, 30)), ("Game", Rect(45, 10, 90, 30))]), Line([("Options", Rect(10, 50, 70, 70))])]
        read = await use(app, "screen_read")
        assert "New Game" in read.content and read.data["source"] == "text recognition"
        assert (await use(app, "ui_click", name="Options")).ok
        assert screen.log[0][2:] == (100 + 40, 100 + 60)

    async def test_checkbox_reports_its_new_state(self, app, screen):
        window, _ = notepad(screen)
        screen.add(window, "checkbox", "Word wrap", 300, 640, checked=False)
        assert "now checked" in (await use(app, "ui_click", name="word wrap")).content


class TestOwnerStaysInControl:
    async def test_moving_the_mouse_takes_over(self, app, screen):
        notepad(screen)
        screen.pos = (10, 700)

        def grab(x, y):
            screen.pos = (x + 200, y)

        screen.on_move = grab
        result = await use(app, "ui_click", name="Save")
        assert "You moved the mouse" in result.summary and screen.clicks == 0

    async def test_top_left_corner_is_an_emergency_stop(self, app, screen):
        notepad(screen)
        screen.on_move = lambda x, y: setattr(screen, "pos", (0, 0))
        result = await use(app, "ui_click", name="Save")
        assert not result.ok and app.estop.active and screen.clicks == 0

    async def test_emergency_stop_during_typing(self, app, screen):
        _, field = notepad(screen)
        screen.on_char = lambda text: app.estop.trigger("hotkey") if len(field.value) > 20 else None
        await use(app, "type_text", text="x" * 500)
        assert 20 < len(field.value) < 60 and not screen.held

    async def test_cancelling_a_drag_releases_the_button(self, app, screen):
        notepad(screen)
        app.settings.update({"desktop": {"move_duration_s": 0.5}})
        await app.desktop.run(app.desktop.read)
        task = asyncio.create_task(use(app, "mouse", action="drag", x=740, y=650, to_x=200, to_y=200))
        while not screen.held:
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not screen.held

    async def test_a_hung_program_does_not_block_the_next_action_or_act_later(self, app, screen):
        import threading
        import time

        notepad(screen)
        release = threading.Event()

        def hung():
            release.wait(5)
            app.desktop._press("left", 0)  # must not happen once the job was given up

        with pytest.raises(DesktopError, match="did not answer"):
            await app.desktop.run(hung, timeout=0.1)
        assert (await app.desktop.run(app.desktop.target)).title == "Untitled - Notepad"
        release.set()
        time.sleep(0.1)
        assert screen.clicks == 0


class TestOffLimits:
    async def test_password_managers_are_neither_read_nor_touched(self, app, screen):
        window = screen.window("Vault - KeePassXC", "KeePassXC.exe")
        screen.add(window, "button", "Copy password", 200, 200)
        for tool, args in (("screen_read", {}), ("ui_click", {"name": "Copy password"}), ("type_text", {"text": "x"}), ("press_keys", {"keys": "ctrl+c"}), ("screen_look", {"question": "what is here"}), ("screen_capture", {})):
            result = await use(app, tool, **args)
            assert not result.ok and "hands-off" in result.summary, tool
        assert not screen.log

    async def test_whole_screen_pictures_black_out_hands_off_windows(self, app, screen):
        screen.window("Vault", "keepass.exe", Rect(200, 200, 400, 400))
        image, _ = await app.desktop.run(app.desktop.capture, "", True)
        assert image.getpixel((300, 300)) == (0, 0, 0) and image.getpixel((600, 600)) != (0, 0, 0)

    async def test_password_fields(self, app, screen):
        window = screen.window("Sign in", "app.exe")
        secret = screen.add(window, "text field", "Password", 200, 300, password=True, value="hunter2")
        read = await use(app, "screen_read")
        assert "hunter2" not in read.content and "(password, hidden)" in read.content
        screen.focus_on = secret
        assert "never handles passwords" in (await use(app, "type_text", text="abc")).summary
        assert "never handles passwords" in (await use(app, "type_text", text="abc", into="Password")).summary
        assert not screen.typed

    async def test_own_control_panel_can_never_be_operated(self, app, screen):
        """Otherwise a model could press its own Approve button."""
        panel = screen.window(f"{UI_TITLE} - Google Chrome", "chrome.exe")
        screen.add(panel, "button", "Approve", 500, 500)
        assert not (await use(app, "ui_click", name="Approve")).ok
        assert not (await use(app, "ui_click", name="Approve", window="JARVIS")).ok
        assert not (await use(app, "press_keys", keys="enter")).ok and not screen.log

    async def test_the_window_behind_the_control_panel_is_meant(self, app, screen):
        _, field = notepad(screen)
        screen.window(f"{UI_TITLE} - Edge", "msedge.exe")
        assert (await use(app, "type_text", text="hello")).ok and field.value == "hello"

    async def test_approvals_are_refused_while_jarvis_is_typing(self, app, screen):
        notepad(screen)
        assert app.desktop.recent_input() == ""
        await use(app, "press_keys", keys="ctrl+s")
        assert "JARVIS was using" in app.desktop.recent_input()

    async def test_administrator_windows_get_a_clear_message(self, app, screen):
        screen.window("Task Manager", "taskmgr.exe", elevated=True)
        assert "administrator" in (await use(app, "press_keys", keys="f5")).summary


class TestTyping:
    async def test_hindi_and_line_breaks(self, app, screen):
        _, field = notepad(screen)
        result = await use(app, "type_text", text="नमस्ते दुनिया\nline 2")
        assert result.ok and field.value == "नमस्ते दुनियाline 2" and ("key", "enter") in screen.log

    async def test_text_stays_out_of_the_log(self, app, screen):
        notepad(screen)
        await use(app, "type_text", text="my private diary")
        assert "diary" not in str(app.db.query("SELECT args, result, summary FROM tool_calls")) + str(app.audit.search(limit=50))

    async def test_focus_stolen_in_the_middle(self, app, screen):
        _, field = notepad(screen)
        screen.on_char = lambda text: screen.window("Chat", "chat.exe") if len(field.value) == 16 else None
        result = await use(app, "type_text", text="a" * 200)
        assert not result.ok and "Another window came to the front" in result.summary and len(field.value) < 40

    async def test_keys_and_tokens_are_never_typed(self, app, screen):
        notepad(screen)
        assert not (await use(app, "type_text", text="key: gsk_abcdefghijklmnopqrstuvwxyz")).ok and not screen.typed

    async def test_typing_into_a_terminal_follows_the_rules_for_commands(self, app, screen, approve):
        screen.window("Windows PowerShell", "WindowsTerminal.exe")
        assert (await use(app, "type_text", text="echo hello", submit=True)).ok
        blocked = await use(app, "type_text", text="Set-MpPreference -DisableRealtimeMonitoring $true", submit=True)
        assert not blocked.ok and "never runs it" in blocked.summary
        approve(False)
        assert not (await use(app, "type_text", text="Remove-Item notes.txt", submit=True)).ok
        assert app.db.one("SELECT level FROM approvals")["level"] == 4
        assert not (await use(app, "press_keys", keys="enter")).ok  # would run whatever is typed there
        assert not (await use(app, "type_text", text="git status", submit=True)).ok  # nobody knows which folder the window is in
        assert screen.typed == "echo hello"


class TestAfterOutsideContent:
    async def test_input_asks_once_the_task_has_read_a_page(self, app, screen, approve):
        notepad(screen)
        approve(False)
        who = Requester("agent:desktop", run_id="run_2", tainted=True)
        assert not (await use(app, "ui_click", who, name="Save")).ok and screen.clicks == 0


class TestWindows:
    async def test_switch_minimize_close(self, app, screen):
        notepad(screen)
        screen.window("Inbox - Google Chrome", "chrome.exe")
        assert (await use(app, "window_control", action="focus", window="notepad")).ok
        assert screen.stack[0].process == "notepad.exe"
        assert (await use(app, "window_control", action="minimize", window="chrome")).ok
        assert (await use(app, "window_control", action="close", window="notepad")).ok
        assert [w.process for w in screen.stack] == ["chrome.exe"]

    async def test_close_that_asks_to_save_is_not_reported_as_closed(self, app, screen):
        notepad(screen)
        screen.on_close = lambda window: False
        result = await use(app, "window_control", action="close")
        assert not result.ok and "asking whether to save" in result.summary

    async def test_unknown_window_lists_the_open_ones(self, app, screen):
        notepad(screen)
        assert "Untitled - Notepad" in (await use(app, "window_control", action="focus", window="photoshop")).summary

    async def test_list_is_marked_private_and_untrusted(self, app, screen):
        notepad(screen)
        result = await use(app, "window_list")
        assert result.private and result.untrusted and "* Untitled - Notepad" in result.content


class TestClipboardAndSelection:
    async def test_copying_text(self, app, screen):
        assert (await use(app, "clipboard", action="write", text="hello")).ok and screen.clip == "hello"
        read = await use(app, "clipboard")
        assert read.content == "hello" and read.private and read.untrusted
        assert not (await use(app, "clipboard", action="write", text="gsk_abcdefghijklmnopqrstuvwxyz")).ok and screen.clip == "hello"

    async def test_selecting_text(self, app, screen):
        window, _ = notepad(screen)
        screen.texts[window.handle] = "one two three"
        assert (await use(app, "text_select", text="two")).ok
        assert "was not found" in (await use(app, "text_select", text="nine")).summary

    async def test_scroll_and_screenshot(self, app, screen):
        notepad(screen)
        assert (await use(app, "scroll", direction="down", amount=3)).ok and ("wheel", -1) in [e[:2] for e in screen.log] or ("wheel", -3) in screen.log
        shot = await use(app, "screen_capture")
        picture = app.paths.captures / shot.data["capture"]
        assert picture.read_bytes()[:4] == b"\x89PNG"
        os.utime(picture, (time.time() - 90 * 60,) * 2)
        upkeep = asyncio.create_task(app._upkeep())
        await asyncio.sleep(0.05)
        upkeep.cancel()
        assert not picture.exists()  # screenshots are kept for 30 minutes only


class TestLooking:
    async def test_same_picture_and_question_uses_the_model_once(self, app, screen, fleet, approve):
        approve(True)
        window, _ = notepad(screen)
        fleet.scripts["g1"] = [{"text": "A text editor."}, {"text": "Now it is red."}]
        for _ in range(3):
            assert (await use(app, "screen_look", question="What is this?")).content == "A text editor."
        assert fleet.count("g1") == 1
        screen.marks[window.handle] = 200
        assert (await use(app, "screen_look", question="What is this?")).content == "Now it is red."

    async def test_pictures_go_to_the_cloud_only_with_consent(self, app, screen, fleet, approve):
        approve(False)
        notepad(screen)
        app.models.update_model("ollama/qwen-test:4b", {"vision": True, "roles": ["chat", "vision"]})
        assert (await use(app, "screen_look", question="What is this?")).ok
        assert fleet.count("g1") == 0 and fleet.count("qwen-test:4b") == 1
        assert "a picture of your screen" in app.db.one("SELECT summary FROM approvals")["summary"]

    async def test_visual_match_is_confirmed_before_the_click(self, app, screen, fleet, approve):
        app.settings.update({"routing": {"private_data_to_cloud": "allow"}})
        notepad(screen)
        fleet.scripts["g1"] = [{"text": '```json\n{"found": true, "x": 800, "y": 920}\n```'}]
        spot = await use(app, "screen_locate", description="the disk icon")
        assert (spot.data["x"], spot.data["y"]) == (740, 652)
        approve(True)
        assert (await use(app, "ui_click", ref="e1", snapshot=spot.data["snapshot"])).ok
        assert "by its looks" in app.db.one("SELECT reason FROM approvals")["reason"] and screen.clicks == 1


class TestOpening:
    async def test_scripts_are_run_only_with_approval(self, app, approve, monkeypatch):
        opened = []
        monkeypatch.setattr("jarvis.tools.desktop._shell_open", opened.append)
        (app.work / "setup.bat").write_text("echo hi")
        (app.work / "notes.txt").write_text("hi")
        approve(False)
        assert (await use(app, "path_open", path="notes.txt")).ok
        assert not (await use(app, "path_open", path="setup.bat")).ok
        assert [Path(o).name for o in opened] == ["notes.txt"]

    async def test_own_folders_open_without_being_authorized(self, app, monkeypatch, tmp_path):
        opened = []
        monkeypatch.setattr("jarvis.tools.desktop._shell_open", opened.append)
        monkeypatch.setenv("HOME", str(tmp_path / "me"))
        monkeypatch.setenv("USERPROFILE", str(tmp_path / "me"))
        (tmp_path / "me" / "Downloads").mkdir(parents=True)
        (tmp_path / "me" / "Other").mkdir()
        assert (await use(app, "path_open", path="~/Downloads")).ok
        assert not (await use(app, "path_open", path="~/Other")).ok and len(opened) == 1

    async def test_web_page_in_the_owners_browser(self, app, monkeypatch):
        opened = []
        monkeypatch.setattr("jarvis.tools.desktop._shell_open", opened.append)
        assert (await use(app, "web_open", url="http://127.0.0.1:5173/")).ok and opened == ["http://127.0.0.1:5173/"]

    @pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "http://user:pw@host.example", "ms-settings:privacy"])
    async def test_only_web_addresses(self, app, monkeypatch, url):
        monkeypatch.setattr("jarvis.tools.desktop._shell_open", lambda t: pytest.fail("opened"))
        assert not (await use(app, "web_open", url=url)).ok

    def test_program_names(self):
        menu = {"Visual Studio Code": "vsc", "Google Chrome": "Chrome", "Notepad": "np", "Notepad++": "npp"}
        assert locate("vs code", menu) == ("Visual Studio Code", "shell:AppsFolder\\vsc")
        assert locate("notepad", menu)[0] == "Notepad"
        assert locate("Visual Studio", {"Visual Studio 2026": "a"})[0] == "Visual Studio 2026"
        with pytest.raises(DesktopError, match="Google Chrome"):
            locate("google crow", menu)

    @pytest.mark.parametrize("heard, title", [("s code", "Visual Studio Code"), ("out look", "Outlook"), ("out's look", "Outlook"), ("sack", "Slack"), ("taskmanager", "Task Manager"), ("gogle chrome", "Google Chrome"), ("note pad", "Notepad")])
    def test_misheard_and_mistyped_names(self, heard, title):
        """As Whisper wrote them down."""
        menu = {t: t for t in ("Visual Studio Code", "Visual Studio 2026", "Outlook", "Slack", "Task Manager", "Google Chrome", "Notepad", "Notepad++", "Steam", "Microsoft Teams", "Word", "Excel", "Uninstall Slack")}
        assert locate(heard, menu)[0] == title

    def test_a_name_that_fits_two_programs_is_not_guessed(self):
        with pytest.raises(DesktopError, match="Did you mean"):
            locate("steams", {"Steam": "s", "Teams": "t"})

    async def test_uninstallers_are_never_started_by_accident(self, app):
        menu = {"Uninstall Foo Player": "u", "Foo Repair": "r"}
        for name in ("foo", "foo player", "uninstal foo playr"):
            with pytest.raises(DesktopError):
                locate(name, menu)
        tool = app.tools.get("app_open")
        for name, level in (("Uninstall Foo Player", Level.ELEVATED), ("Notepad", Level.NORMAL)):
            assert tool.assess(tool.params(name=name), None).level == level


def test_names_and_keys():
    assert fold("&Save  As...") == "save as" and fold("Ｓave…") == "save"
    assert parse_keys("Shift + Ctrl+s") == ["shift", "ctrl", "s"] and parse_keys("Escape") == ["escape"] and parse_keys("ctrl++") == ["ctrl", "+"]
    with pytest.raises(DesktopError):
        parse_keys("a+b+c+d+e+f")


async def test_without_windows_it_says_so(app):
    import sys

    if sys.platform != "win32":
        assert "Windows only" in (await use(app, "window_list")).summary
