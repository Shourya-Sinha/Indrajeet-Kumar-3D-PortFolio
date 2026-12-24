"""Drives a real Windows desktop: real programs, real mouse and keyboard, real UI Automation.

Runs in CI on a Windows machine. On your own computer set JARVIS_LIVE_DESKTOP=1 and leave the mouse
alone for a minute.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from jarvis.security.permissions import Requester

pytestmark = pytest.mark.live_desktop

FORM = r"""
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
$f = New-Object Windows.Forms.Form; $f.Text = 'Jarvis Test Form'; $f.Size = '520,420'; $f.StartPosition = 'CenterScreen'; $f.TopMost = $true
function Add($type, $text, $x, $y, $w, $h) { $c = New-Object "Windows.Forms.$type"; $c.Text = $text; $c.SetBounds($x, $y, $w, $h); $c.AccessibleName = $text; $f.Controls.Add($c); $c }
$label = Add 'Label' 'Waiting' 20 20 300 24
$go = Add 'Button' 'Press me' 20 60 120 32; $go.Add_Click({ $label.Text = 'Pressed'; $label.AccessibleName = 'Pressed' })
$a = Add 'Button' 'Save' 20 110 120 32; $b = Add 'Button' 'Save' 160 110 120 32
$off = Add 'Button' 'Locked' 300 110 120 32; $off.Enabled = $false
$check = Add 'CheckBox' 'Remember me' 20 160 160 24
$name = Add 'TextBox' '' 20 200 300 24; $name.AccessibleName = 'Full name'
$secret = Add 'TextBox' '' 20 240 300 24; $secret.AccessibleName = 'Password'; $secret.UseSystemPasswordChar = $true; $secret.Text = 'hunter2'
$list = Add 'ListBox' '' 340 160 140 160; $list.AccessibleName = 'Items'; 1..60 | % { [void]$list.Items.Add("Item $_") }
$f.Add_Shown({ $f.Activate() })
[void]$f.ShowDialog()
"""


@pytest.fixture
async def use(app):
    scratch: dict = {}

    async def call(tool, **args):
        return await app.executor.execute(tool, args, Requester("agent:desktop", run_id="live"), scratch=scratch)

    yield call


async def window(app, title, seconds=20):
    for _ in range(int(seconds * 5)):
        found = [w for w in await app.desktop.run(app.desktop.windows) if title.lower() in w.title.lower()]
        if found:
            return found[0]
        await asyncio.sleep(0.2)
    raise AssertionError(f"no window '{title}'; open: {[w.title for w in await app.desktop.run(app.desktop.windows)]}")


@pytest.fixture
async def form(app, tmp_path):
    script = tmp_path / "form.ps1"
    script.write_text(FORM, encoding="utf-8")
    process = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-STA", "-WindowStyle", "Hidden", "-File", str(script)])
    yield await window(app, "Jarvis Test Form", 40)
    process.kill()
    process.wait(10)


class TestForm:
    async def test_reads_controls(self, use, form):
        result = await use("screen_read", window="Jarvis Test Form")
        assert result.ok, result.summary
        for text in ("button 'Press me'", "checkbox 'Remember me'", "text field 'Full name'", "[disabled]", "(password, hidden)"):
            assert text in result.content, result.content
        assert "hunter2" not in result.content

    async def test_click_by_name_really_clicks(self, use, form):
        result = await use("ui_click", name="press me", window="Jarvis Test Form")
        assert result.ok, result.summary
        assert "Pressed" in (await use("screen_read", window="Jarvis Test Form")).content

    async def test_two_controls_with_one_name(self, use, form):
        result = await use("ui_click", name="Save", window="Jarvis Test Form")
        assert not result.ok and "2 controls match" in result.summary, result.summary

    async def test_checkbox(self, use, form):
        result = await use("ui_click", name="Remember me", window="Jarvis Test Form")
        assert "now checked" in result.content, result.content

    async def test_disabled_button(self, use, form):
        assert "greyed out" in (await use("ui_click", name="Locked", window="Jarvis Test Form")).summary

    async def test_typing_into_a_named_field_in_three_scripts(self, use, form):
        text = "Indrajeet इंद्रजीत 😀"
        result = await use("type_text", text=text, into="Full name", window="Jarvis Test Form")
        assert result.ok, result.summary
        assert text in (await use("screen_read", window="Jarvis Test Form")).content

    async def test_password_field_is_refused(self, use, form):
        result = await use("type_text", text="abc", into="Password", window="Jarvis Test Form")
        assert not result.ok and "never handles passwords" in result.summary

    async def test_scrolling_a_list(self, app, use, form):
        read = await use("screen_read", window="Jarvis Test Form")
        spot = next(line for line in read.content.splitlines() if "'Item 1'" in line).rsplit("@", 1)[1]
        x, y = map(int, spot.split(","))
        assert (await use("mouse", action="move", x=x, y=y)).ok
        assert (await use("scroll", direction="down", amount=10, window="Jarvis Test Form")).ok
        assert "'Item 1'" not in (await use("screen_read", window="Jarvis Test Form")).content

    async def test_window_states(self, use, form, app):
        for action, state in (("minimize", "minimized"), ("restore", "normal"), ("maximize", "maximized")):
            result = await use("window_control", action=action, window="Jarvis Test Form")
            assert result.ok, result.summary
            assert (await window(app, "Jarvis Test Form")).state == state
        assert (await use("window_control", action="close", window="Jarvis Test Form")).ok
        assert "Jarvis Test Form" not in (await use("window_list")).content

    async def test_mark_on_screen_lets_clicks_through(self, app, use, form):
        import ctypes
        from ctypes import wintypes

        assert (await use("annotate", target="Press me", window="Jarvis Test Form", text="Click here", seconds=4)).ok
        await asyncio.sleep(2)
        assert app.processes.live, "the mark ended early"
        x, y = form.rect.center
        under = ctypes.windll.user32.GetAncestor(ctypes.windll.user32.WindowFromPoint(wintypes.POINT(x, y)), 2)
        assert under == form.handle


class TestNotepad:
    async def test_write_copy_save_and_close(self, app, use, tmp_path):
        """The everyday chain: open a program by name, type, use a menu and a dialog, check the file."""
        opened = await use("app_open", name="Notepad")
        assert opened.ok, opened.summary
        try:
            await window(app, "notepad")
            text = "Hello from JARVIS. नमस्ते दुनिया."
            typed = await use("type_text", text=text, window="notepad")
            assert typed.ok, typed.summary
            read = await use("screen_read", window="notepad")
            assert text in read.content, read.content

            assert (await use("press_keys", keys="ctrl+a", window="notepad")).ok
            assert (await use("press_keys", keys="ctrl+c", window="notepad")).ok
            assert text in (await use("clipboard", action="read")).content

            seen = await use("screen_read", window="notepad", recognize="always")
            assert "Hello from JARVIS" in seen.content, seen.content

            assert not (await use("window_control", action="close", window="notepad")).ok  # it asks to save first
            await use("press_keys", keys="escape")

            target = tmp_path / "note from jarvis.txt"
            assert (await use("press_keys", keys="ctrl+s", window="notepad")).ok
            await asyncio.sleep(2)
            assert (await use("type_text", text=str(target), replace=True, submit=True, window="notepad")).ok
            for _ in range(50):
                if target.exists() and target.stat().st_size:
                    break
                await asyncio.sleep(0.1)
            assert text in target.read_text(encoding="utf-8")
            closed = await use("window_control", action="close", window="note from jarvis")
            assert closed.ok, closed.summary
        finally:
            subprocess.run(["taskkill", "/f", "/im", "notepad.exe"], capture_output=True)


class TestSeeing:
    async def test_program_without_controls_is_read_by_text_recognition(self, app, use, tmp_path):
        script = tmp_path / "canvas.py"
        script.write_text(textwrap.dedent('''
            import ctypes, tkinter as tk
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            root = tk.Tk(); root.title("Canvas Program"); root.geometry("600x300+120+120"); root.attributes("-topmost", True)
            canvas = tk.Canvas(root, bg="white"); canvas.pack(fill="both", expand=True)
            canvas.create_text(150, 60, text="Start Game", font=("Segoe UI", 22))
            canvas.create_text(150, 160, text="Options", font=("Segoe UI", 22))
            canvas.bind("<Button-1>", lambda e: root.title("Canvas Program clicked " + ("start" if e.y < 110 else "options")))
            root.mainloop()
        '''))
        process = subprocess.Popen([sys.executable, str(script)])
        try:
            await window(app, "Canvas Program")
            await asyncio.sleep(1)
            clicked = await use("ui_click", name="Options", window="Canvas Program")
            assert clicked.ok, clicked.summary
            await window(app, "clicked options", 5)
        finally:
            process.kill()

    async def test_screenshot(self, app, use, form):
        result = await use("screen_capture", window="Jarvis Test Form")
        assert result.ok, result.summary
        from PIL import Image

        image = Image.open(app.paths.captures / result.data["capture"])
        assert image.width > 300 and len(image.convert("L").getcolors(256) or range(300)) > 5


class TestSystem:
    async def test_powershell(self, app, use):
        result = await use("terminal_run", command="Write-Output 'नमस्ते'; Get-Location | Select-Object -ExpandProperty Path")
        assert result.ok and "नमस्ते" in result.content and str(app.work) in result.content, result.content

    async def test_powershell_failure_is_reported(self, app, approve):
        approve(True)
        result = await app.executor.execute("terminal_run", {"command": "python -c \"import sys; print('bad'); sys.exit(3)\""}, Requester("agent:coding", run_id="live"))
        assert not result.ok and "3" in result.summary and "bad" in result.content

    async def test_timeout_ends_the_whole_process_tree(self, app, approve):
        import psutil

        approve(True)
        started = time.monotonic()
        code = "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(77)']); time.sleep(77)"
        result = await app.executor.execute("terminal_run", {"command": f'python -c "{code}"', "timeout_s": 5}, Requester("agent:coding", run_id="live"))
        assert not result.ok and time.monotonic() - started < 20
        await asyncio.sleep(0.5)
        left = [p for p in psutil.process_iter(["cmdline"]) if "time.sleep(77)" in " ".join(p.info["cmdline"] or [])]
        assert not left

    async def test_status_and_devices_that_are_missing(self, use):
        status = await use("system_status")
        assert status.ok and "GB" in status.content
        for tool, args in (("volume", {"action": "get"}), ("brightness", {"action": "get"})):
            result = await use(tool, **args)  # a server has neither: the message must be clear, not a traceback
            assert result.ok or "Error" not in result.summary, result.summary

    async def test_delete_goes_to_the_recycle_bin(self, app, approve):
        approve(True)
        (app.work / "old.txt").write_text("x")
        result = await app.executor.execute("file_delete", {"path": "old.txt"}, Requester("agent:file", run_id="live"))
        assert result.ok and not (app.work / "old.txt").exists() and result.data["recoverable"], result.summary

    async def test_nothing_is_deleted_for_good(self, app, approve):
        """With the bin switched off for a drive, Windows deletes for good and says nothing."""
        import ctypes
        import winreg

        from jarvis.core.trash import _BIN, _drive, final_because

        approve(True)
        keep = app.work / "keep.txt"
        keep.write_text("x")
        assert final_because(keep, 1) == "" and "larger" in final_because(keep, 1 << 50)
        name = ctypes.create_unicode_buffer(80)
        assert ctypes.WinDLL("kernel32").GetVolumeNameForVolumeMountPointW(_drive(keep), name, 80)
        place = rf"{_BIN}\{name.value.partition('Volume')[2].strip(chr(92))}"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, place, 0, winreg.KEY_ALL_ACCESS) as key:
            try:
                before = winreg.QueryValueEx(key, "NukeOnDelete")[0]
            except OSError:
                before = 0
            winreg.SetValueEx(key, "NukeOnDelete", 0, winreg.REG_DWORD, 1)
            try:
                result = await app.executor.execute("file_delete", {"path": "keep.txt"}, Requester("agent:file", run_id="live"))
            finally:
                winreg.SetValueEx(key, "NukeOnDelete", 0, winreg.REG_DWORD, before)
        assert not result.ok and "switched off" in result.summary and keep.exists()

    async def test_a_search_does_not_follow_a_junction(self, app, tmp_path):
        """A folder that leads somewhere else. Everybody may make one, without extra rights."""
        (tmp_path / "private").mkdir()
        (tmp_path / "private" / "diary.txt").write_text("budget secret")
        (app.work / "budget.txt").write_text("budget here")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(app.work / "way out"), str(tmp_path / "private")], check=True, capture_output=True)
        who = Requester("agent:file", run_id="live")
        for where, query in (("content", "budget"), ("name", "diary"), ("name", "budget")):
            found = await app.executor.execute("file_search", {"query": query, "where": where}, who)
            assert [Path(h["path"]).name for h in found.data["hits"]] == ([] if query == "diary" else ["budget.txt"])
        assert not (await app.executor.execute("file_read", {"path": "way out/diary.txt"}, who)).ok

    async def test_any_console_window_counts_as_a_terminal(self, app, use, tmp_path):
        """What is typed there goes to a program that reads commands, whatever its name is."""
        script = tmp_path / "ask.py"
        script.write_text("import ctypes, time\nctypes.windll.kernel32.SetConsoleTitleW('Jarvis Console Test')\ntime.sleep(60)\n")
        process = subprocess.Popen(["conhost.exe", sys.executable, str(script)], creationflags=subprocess.CREATE_NEW_CONSOLE)
        try:
            found = await window(app, "Jarvis Console Test")
            assert found.console and await app.desktop.run(app.desktop.is_terminal, found), found
        finally:
            process.kill()

    def test_credential_store(self, tmp_path):
        from jarvis.config.secrets import SecretStore

        store = SecretStore(tmp_path, "keyring")
        store.set("provider:test", "value-1234567890")
        assert SecretStore(tmp_path, "keyring").get("provider:test") == "value-1234567890"
        store.delete("provider:test")
        assert SecretStore(tmp_path, "keyring").get("provider:test") is None
        assert not any("value-1234567890" in p.read_text(errors="ignore") for p in Path(tmp_path).rglob("*") if p.is_file())


class TestVoice:
    async def test_windows_voices_speak(self, app):
        from jarvis.voice.speak import SapiEngine, choose

        engine = SapiEngine()
        voices = await asyncio.to_thread(engine.voices)
        assert voices, "Windows has at least one voice"
        voice = choose(voices, "en")
        sound, rate = await asyncio.to_thread(engine.render, "JARVIS is ready. The build passed.", voice.id, 1.0)
        assert rate == 22050 and len(sound) > rate and abs(sound).max() > 2000, (voice, len(sound))
        fast, _ = await asyncio.to_thread(engine.render, "JARVIS is ready. The build passed.", voice.id, 1.6)
        assert len(fast) < len(sound) * 0.85

    async def test_stop_key_works_from_any_program(self, app, use, form):
        """The key is pressed for real while another program is in front."""
        app.settings.update({"desktop": {"stop_hotkey": "ctrl+alt+shift+f9", "talk_hotkey": "ctrl+alt+shift+f10"}})
        await asyncio.sleep(0.3)
        assert set(app.voice.hotkeys.active) == {"stop", "talk"}, app.voice.hotkeys.problems
        backend = app.desktop._b

        def press(key):
            for name, down in (("ctrl", 1), ("alt", 1), ("shift", 1), (key, 1), (key, 0), ("shift", 0), ("alt", 0), ("ctrl", 0)):
                backend.key(name, bool(down))
                time.sleep(0.02)

        sub = app.bus.subscribe("voice.error")
        await asyncio.to_thread(press, "f10")
        assert "microphone" in (await asyncio.wait_for(sub.get(), 5)).data["message"]  # this machine has none
        await asyncio.to_thread(press, "f9")
        for _ in range(50):
            if app.estop.active:
                break
            await asyncio.sleep(0.05)
        assert app.estop.active


class TestSecurity:
    async def test_windows_logs_and_settings_are_read(self, app, use, record_property):
        """The reading script on real Windows: every part either answers or says why it could not."""
        result = await use("events_check", hours=48)
        record_property("events", result.content[:3000])
        assert result.ok and "Firewall:" in result.content and "programs start with Windows" in result.content and "scheduled tasks" in result.content

    async def test_defender_reports_without_acting(self, app, use, record_property):
        from jarvis.seclab.engines import defender_path

        if defender_path() is None:
            pytest.skip("this Windows has no Defender")
        folder = app.work / "mail"
        folder.mkdir()
        # The official antivirus test file. The protection of a normal computer may remove it at once.
        (folder / "test.com").write_bytes(b"X5O!P%@AP[4\\PZX54(P^)7CC)7}" + b"$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*")
        result = await use("malware_scan", path=str(folder))
        record_property("defender", result.content[:2500])
        assert result.data["engines"]["yara"]["status"] == "ok" or not (folder / "test.com").exists()
        if result.data["engines"]["defender"]["status"] == "ok":
            assert any("EICAR" in f["title"] for f in app.security.findings(category="malware")) and (folder / "test.com").exists()

    async def test_open_ports_name_their_programs(self, use):
        result = await use("port_scan")
        assert any(e["port"] == 135 for e in result.data["ports"]) and any(e["program"] for e in result.data["ports"])

    async def test_notification(self, app, record_property):
        """Servers may have no notification service; then JARVIS says so instead of failing."""
        from jarvis.desktop.winsys import toast

        problem = await toast(app.processes, "JARVIS", 'Tea is ready & "hot" <now>; $(1+1)')
        record_property("notification", problem or "shown")
        assert not problem or "notification" in problem.lower() or "0x" in problem.lower() or "Element not found" in problem, problem
