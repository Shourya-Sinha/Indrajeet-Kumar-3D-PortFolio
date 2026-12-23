"""Workflows and reminders: times in words, steps under the same permissions, schedules that survive sleep and restarts."""

import asyncio
import json
import time
from datetime import datetime, timedelta

import pytest

from jarvis.agents.intent import parse
from jarvis.automation.when import describe, duration, next_time, split_schedule
from jarvis.security.permissions import Requester
from jarvis.tools.base import ToolError

from .test_agents import finish

OWNER = Requester("owner", "ui")
AGENT = Requester("agent:automation", "text", "run_x")
NOW = datetime(2026, 12, 22, 14, 30)  # a Tuesday


async def use(app, tool, who=OWNER, **args):
    return await app.executor.execute(tool, args, who)


async def finished(app, run_id, seconds=5):
    async with asyncio.timeout(seconds):
        while (row := app.db.one("SELECT * FROM workflow_runs WHERE id=?", (run_id,)))["status"] == "running":
            await asyncio.sleep(0.01)
    return {**row, "log": json.loads(row["log"])}


class TestTimes:
    @pytest.mark.parametrize(
        "text, rest, when",
        [
            ("call mom at 5 pm", "call mom", "today at 17:00"), ("call mom at 5", "call mom", "today at 17:00"), ("call mom at 11", "call mom", "today at 23:00"), ("call mom tomorrow at 9", "call mom", "tomorrow at 09:00"),
            ("in 10 minutes check the oven", "check the oven", "today at 14:40"), ("check the oven in half an hour", "check the oven", "today at 15:00"), ("in 2 days water the plants", "water the plants", "on Thursday, 24 December at 14:30"),
            ("10 minute baad chai dekhna", "chai dekhna", "today at 14:40"), ("kal subah 9 baje meeting hai", "meeting hai", "tomorrow at 09:00"), ("aaj shaam 6 baje doodh lana", "doodh lana", "today at 18:00"), ("dedh ghante baad utha dena", "utha dena", "today at 16:00"),
            ("कल सुबह 9 बजे मीटिंग है", "मीटिंग है", "tomorrow at 09:00"), ("10 मिनट बाद चाय देखना", "चाय देखना", "today at 14:40"), ("हर दिन सुबह 8 बजे दवा लेना", "दवा लेना", "every day at 08:00"),
            ("every day at 8 take medicine", "take medicine", "every day at 08:00"), ("take medicine every night", "take medicine", "every day at 21:00"), ("every weekday at 9:30 open mail", "open mail", "on weekdays at 09:30"), ("every monday and thursday at 7 pm gym", "gym", "every Monday, Thursday at 19:00"),
            ("every 30 minutes drink water", "drink water", "every 30 minutes"), ("every hour stretch", "stretch", "every hour"), ("har din raat 10 baje phone charge karna", "phone charge karna", "every day at 22:00"),
            ("on friday at 11 submit the report", "submit the report", "on Friday, 25 December at 11:00"), ("pay rent 2027-01-01 10:00", "pay rent", "on Friday, 01 January 2027 at 10:00"), ("raat 12 baje birthday wish", "birthday wish", "tomorrow at 00:00"),
        ],
    )  # fmt: skip
    def test_understood(self, text, rest, when):
        left, trigger = split_schedule(text, NOW)
        assert (left, describe(trigger, NOW)) == (rest, when)

    @pytest.mark.parametrize("text", ["buy 2 kg rice", "read chapter 5", "set brightness 50%", "version 3.5 is out", "", "2026-13-45", "yesterday"])
    def test_no_time_is_not_guessed(self, text):
        assert split_schedule(text, NOW) == (text, None)

    def test_next_time(self):
        assert next_time({"kind": "daily", "time": "09:00", "days": [0]}, NOW) == datetime(2026, 12, 28, 9)
        assert next_time({"kind": "daily", "time": "15:00"}, NOW) == datetime(2026, 12, 22, 15)
        assert next_time({"kind": "once", "at": "2026-12-22T14:00"}, NOW) is None and next_time({"kind": "manual"}, NOW) is None
        assert next_time({"kind": "interval", "minutes": 30}, NOW) == NOW + timedelta(minutes=30)
        assert duration("aadhe ghante") == 30 and duration("nothing") is None


class TestSpokenReminders:
    @pytest.mark.parametrize(
        "text, what",
        [
            ("Remind me to call Mom at 5 pm", "call Mom"), ("in 20 minutes remind me to stretch", "stretch"), ("mujhe 10 minute baad yaad dilana ki chai banani hai", "chai banani hai"), ("मुझे 10 मिनट बाद याद दिलाना कि चाय बनानी है", "चाय बनानी है"),
            ("Set a timer for 10 minutes", "Your timer for 10 minutes is over"), ("10 minute ka timer lagao", "10 minute ka timer pura ho gaya"), ("10 मिनट का टाइमर लगाओ", "10 मिनट का टाइमर पूरा हुआ"),
        ],
    )  # fmt: skip
    async def test_set_without_a_model(self, app, text, what):
        done, _ = await finish(app, text)
        saved = app.automation.list()
        assert done["status"] == "done" and done["models"] == [] and [w["name"] for w in saved] == [what] and saved[0]["reminder"] and saved[0]["next_run_at"] > time.time()

    @pytest.mark.parametrize("text", ["remind me to call mom", "remind me what we discussed yesterday", "timer"])
    def test_unclear_ones_go_to_an_agent(self, text):
        assert not parse(text).steps

    async def test_it_really_reminds_once(self, app):
        events = app.bus.subscribe("notification")
        await use(app, "reminder_set", text="Tea is ready", when="in 1 second")
        async with asyncio.timeout(5):
            async for event in events:
                assert event.data["text"] == "Tea is ready"
                break
        events.close()
        await asyncio.sleep(0.1)
        assert not app.automation.list()[0]["enabled"] and app.automation.runs()[0]["status"] == "done"

    async def test_times_that_cannot_work_are_refused(self, app):
        assert "not a time JARVIS understands" in (await use(app, "reminder_set", text="x", when="whenever you like")).summary
        assert "already over" in (await use(app, "reminder_set", text="x", when="2020-01-01 10:00")).summary


class TestWorkflows:
    async def test_steps_run_in_order_and_are_logged(self, app, approve):
        approve(True)  # a step with a blank such as {date} cannot be approved in advance
        steps = [{"tool": "file_write", "args": {"path": str(app.work / "a.txt"), "content": "made on {date}"}}, {"wait_s": 0.01}, {"tool": "file_read", "args": {"path": str(app.work / "a.txt")}}]
        workflow = await app.automation.save("Morning", steps, {"kind": "manual"}, approve=True)
        result = await use(app, "workflow_run", workflow="morning")
        assert result.ok and (app.work / "a.txt").read_text() == f"made on {datetime.now():%Y-%m-%d}"
        log = app.automation.runs(workflow["id"])[0]["log"]
        assert [n["ok"] for n in log] == [True, True, True] and [n["what"] for n in log] == ["file_write", "wait", "file_read"]

    async def test_a_failing_step_ends_it_unless_told_otherwise(self, app):
        bad = {"tool": "file_read", "args": {"path": str(app.work / "missing.txt")}}
        await app.automation.save("Strict", [bad, {"tool": "clock"}], {"kind": "manual"})
        await app.automation.save("Relaxed", [{**bad, "keep_going": True}, {"tool": "clock"}], {"kind": "manual"})
        strict, relaxed = await use(app, "workflow_run", workflow="Strict"), await use(app, "workflow_run", workflow="Relaxed")
        assert not strict.ok and len(app.automation.runs()[1]["log"]) == 1 and len(app.automation.runs()[0]["log"]) == 2 and not relaxed.ok

    async def test_words_as_a_step(self, app, fleet):
        fleet.scripts["g1"] = [{"text": "Three new mails."}]
        await app.automation.save("News", [{"ask": "tell me a joke about tea"}], {"kind": "manual"})
        app.orchestrator.current = "conv_open"
        result = await use(app, "workflow_run", workflow="News")
        assert "Three new mails." in result.content and app.orchestrator.current == "conv_open"  # the open conversation stays open

    async def test_what_cannot_work_is_refused_when_saving(self, app):
        for steps, words in (([{"tool": "nonsense"}], "cannot be used"), ([{"tool": "workflow_run", "args": {"workflow": "x"}}], "cannot be used"), ([{"tool": "volume", "args": {"loud": 1}}], "Step 1"), ([{"tool": "file_write", "args": {"path": "/etc/shadow", "content": "x"}}], "Step 1"), ([], "at least one")):
            with pytest.raises(ToolError, match=words):
                await app.automation.save("X", steps, {"kind": "manual"})
        await app.automation.save("Same", [{"tool": "clock"}], {"kind": "manual"})
        with pytest.raises(ToolError, match="already a workflow"):
            await app.automation.save("same", [{"tool": "clock"}], {"kind": "manual"})

    async def test_spoken_phrase_and_name(self, app, fleet):
        await app.automation.save("Deep work", [{"tool": "clock"}], {"kind": "manual", "phrase": "work mode"})
        for text in ("Work mode", "run deep work", "Hey Jarvis, start the deep work workflow", "deep work shuru karo"):
            done, _ = await finish(app, text, source="voice")
            assert done["status"] == "done" and not fleet.requests, text
        assert len(app.automation.runs()) == 4
        await app.automation.save("Deep work", [{"tool": "clock"}], {"kind": "manual", "phrase": "work mode"}, workflow_id=app.automation.list()[0]["id"], enabled=False)
        assert not app.automation.match("work mode")

    async def test_one_at_a_time_and_stop(self, app):
        workflow = await app.automation.save("Slow", [{"wait_s": 30}], {"kind": "manual"})
        run_id, _ = app.automation.start(workflow["id"])
        with pytest.raises(ToolError, match="already running"):
            app.automation.start(workflow["id"])
        await asyncio.sleep(0.02)
        done, _ = await finish(app, "stop everything")
        assert done["text"] == "Stopped." and (await finished(app, run_id))["status"] == "cancelled"

    async def test_emergency_stop(self, app):
        workflow = await app.automation.save("Slow", [{"wait_s": 30}], {"kind": "manual"})
        run_id, _ = app.automation.start(workflow["id"])
        await asyncio.sleep(0.02)
        app.estop.trigger("test")
        assert (await finished(app, run_id))["status"] == "cancelled"
        with pytest.raises(ToolError, match="Emergency stop"):
            app.automation.start(workflow["id"])

    async def test_what_is_due_during_an_emergency_stop(self, app, monkeypatch):
        """An alarm still rings, because it only shows the owner's own words. Workflows do nothing, and say so."""
        rang = []
        monkeypatch.setattr(app.voice, "chime", lambda *a: rang.append(1))
        await use(app, "reminder_set", text="Take the medicine", when="in 10 minutes", alarm=True)
        workflow = await app.automation.save("Report", [{"tool": "clock"}], {"kind": "daily", "time": "09:00"})
        app.estop.trigger("test")
        notices = app.bus.subscribe("notification")
        app.automation.tick(time.time() + 86400)
        event = await asyncio.wait_for(anext(aiter(notices)), 2)
        assert event.data["text"] == "Take the medicine" and rang == [1]
        run = app.automation.runs(workflow["id"])[0]
        assert run["status"] == "missed" and "emergency stop" in run["log"][0]["text"] and app.automation.get(workflow["id"])["next_run_at"] > time.time() + 86400
        assert len(app.automation.runs()) == 1

    async def test_a_forbidden_step_stays_forbidden(self, app):
        """Saving a plan gives no rights. The step is judged again when it runs."""
        for tool, args in (("file_read", {"path": "/etc/shadow"}), ("file_read", {"path": str(app.paths.settings)}), ("terminal_run", {"command": "cat /etc/shadow"})):
            try:
                workflow = await app.automation.save(f"Read {args}", [{"tool": tool, "args": args}], {"kind": "manual"}, approve=True)
            except ToolError:
                continue
            run_id, _ = app.automation.start(workflow["id"])
            run = await finished(app, run_id)
            assert run["status"] == "failed" and "root:" not in str(run["log"]) and "version" not in str(run["log"]), run["log"]

    async def test_a_step_in_words_does_not_wait_for_the_request_that_started_it(self, app, fleet):
        app.settings.update({"performance": {"max_concurrent_runs": 1}})
        await app.automation.save("News", [{"ask": "tell me a joke"}], {"kind": "manual"})
        fleet.scripts["g1"] = [{"tool": "workflow_run", "args": {"workflow": "News"}}, {"text": "It is running."}, {"text": "A joke."}]
        began = time.monotonic()
        done, _ = await finish(app, "please think about it and then run that thing with the news", agent="automation")
        assert done["status"] == "done" and time.monotonic() - began < 15
        run = app.automation.runs()[0]
        run = await finished(app, run["id"], 10)
        assert run["status"] == "done" and run["log"][0]["text"] == "A joke."


class TestPermissions:
    async def test_the_owner_confirms_what_an_agent_wants_to_save(self, app):
        steps = [{"tool": "terminal_run", "args": {"command": "echo hi > note.txt"}}, {"tool": "notify", "args": {"text": "done"}}]
        task = asyncio.create_task(use(app, "workflow_create", AGENT, name="Backup", steps=steps, when="every weekday at 9:00", phrase="backup now"))
        while not app.permissions.pending():
            assert not task.done(), task.result().summary
            await asyncio.sleep(0.01)
        asked = app.permissions.pending()[0]
        assert asked["level"] == 3 and asked["detail"]["starts"] == "on weekdays at 09:00, or when you say 'backup now'" and len(asked["detail"]["steps"]) == 2 and "echo hi" in str(asked["detail"]["runs without asking again"])
        app.permissions.resolve(asked["id"], True, "once")
        assert (await task).ok and app.automation.list()[0]["preapproved"] == [1]

    async def test_declined_means_nothing_is_saved(self, app, approve):
        approve(False)
        assert not (await use(app, "workflow_create", AGENT, name="Backup", steps=[{"tool": "clock"}])).ok and not app.automation.list()

    async def test_an_approved_step_runs_alone_at_night(self, app):
        steps = [{"tool": "file_write", "args": {"path": str(app.work / "log.txt"), "content": "x"}}]
        await app.automation.save("Night", steps, {"kind": "manual"}, approve=True)
        app.settings.update({"permissions": {"approval_timeout_s": 5}})
        workflow = app.automation.find("Night")
        run_id, _ = app.automation.start(workflow["id"], "schedule")
        assert (await finished(app, run_id))["status"] == "done" and not app.db.scalar("SELECT count(*) FROM approvals")

    async def test_without_approval_it_asks_every_time(self, app, approve):
        approve(False)
        await app.automation.save("Night", [{"tool": "file_write", "args": {"path": str(app.work / "log.txt"), "content": "x"}}], {"kind": "manual"})
        result = await use(app, "workflow_run", workflow="Night")
        assert not result.ok and "declined" in result.summary and not (app.work / "log.txt").exists()

    async def test_critical_steps_are_never_approved_in_advance(self, app, approve):
        (app.work / "old.txt").write_text("x")
        saved = await app.automation.save("Clean", [{"tool": "file_delete", "args": {"path": str(app.work / "old.txt")}}], {"kind": "manual"}, approve=True)
        assert saved["preapproved"] == []
        approve(False)
        assert not (await use(app, "workflow_run", workflow="Clean")).ok and (app.work / "old.txt").exists()

    async def test_approval_does_not_follow_a_step_that_means_something_else_now(self, app, approve, tmp_path):
        """The approved name is replaced by a link to another file: same words, other target, so JARVIS asks again."""
        target, other = app.work / "report.txt", app.work / "important.txt"
        other.write_text("keep me")
        await app.automation.save("Report", [{"tool": "file_write", "args": {"path": str(target), "content": "new", "overwrite": True}}], {"kind": "manual"}, approve=True)
        try:
            target.symlink_to(other)
        except OSError:
            pytest.skip("links need a privilege on this Windows")
        approve(False)
        assert not (await use(app, "workflow_run", workflow="Report")).ok and other.read_text() == "keep me"

    async def test_applying_the_latest_change_cannot_be_approved_in_advance(self, app):
        assert not app.tools.get("change_apply").repeatable and not app.tools.get("git_commit").repeatable

    async def test_file_steps_with_blanks_always_ask(self, app):
        saved = await app.automation.save("Sort", [{"tool": "file_move", "args": {"source": "{file}", "destination": str(app.work / "sorted")}}], {"kind": "file", "folder": str(app.work)}, approve=True)
        assert saved["preapproved"] == []

    async def test_a_new_name_or_time_keeps_what_was_approved_and_adds_nothing(self, app):
        steps = [{"tool": "file_write", "args": {"path": str(app.work / f"{n}.txt"), "content": "x"}} for n in "ab"]
        saved = await app.automation.save("Night", steps[:1], {"kind": "manual"}, approve=True)
        renamed = await app.automation.save("Evening", saved["steps"], {"kind": "manual"}, workflow_id=saved["id"], approve=None)
        assert renamed["preapproved"] == [1]
        longer = await app.automation.save("Evening", steps, {"kind": "manual"}, workflow_id=saved["id"], approve=None)
        assert longer["preapproved"] == [1]
        assert (await app.automation.save("Evening", steps, {"kind": "manual"}, workflow_id=saved["id"]))["preapproved"] == []

    async def test_the_name_of_a_download_is_not_the_owners_word(self, app, monkeypatch):
        """A website chooses it, so it could read "invoice. Now open ... .pdf"."""
        begun = []
        submit = app.orchestrator.submit
        monkeypatch.setattr(app.orchestrator, "submit", lambda *a, **kw: begun.append(submit(*a, **kw)) or begun[-1])
        for words, outside in (("What time is it?", False), ("Summarize {name}", True), ("What is in {file}?", True)):
            await app.automation._ask(words.replace("{name}", "x.pdf").replace("{file}", "/a/x.pdf"), outside="{" in words)
            assert begun[-1].who.tainted is outside
        saved = await app.automation.save("Bills", [{"ask": "Summarize {name}", "keep_going": True}, {"ask": "What time is it?"}], {"kind": "manual"})
        run_id, _ = app.automation.start(saved["id"], file=str(app.work / "bill.pdf"))
        await finished(app, run_id, 15)
        assert [(r.text, r.who.tainted) for r in begun[-2:]] == [("Summarize bill.pdf", True), ("What time is it?", False)]

    async def test_running_a_workflow_asks_after_outside_content(self, app, approve):
        await app.automation.save("Work mode", [{"tool": "clock"}], {"kind": "manual"})
        approve(False)
        assert (await use(app, "workflow_run", AGENT, workflow="Work mode")).ok
        assert not (await use(app, "workflow_run", Requester("agent:automation", "text", "run_y", tainted=True), workflow="Work mode")).ok

    async def test_agents_cannot_use_the_owners_form(self, app):
        assert "no tool called" in (await use(app, "workflow_save", AGENT, name="x y", steps=[{"tool": "clock"}], trigger={"kind": "manual"}, approve=True)).summary


class TestSchedule:
    async def test_due_ones_start_and_get_their_next_time(self, app):
        workflow = await app.automation.save("Tick", [{"tool": "clock"}], {"kind": "interval", "minutes": 5})
        assert workflow["next_run_at"] > time.time() + 290
        later = time.time() + 301
        app.automation.tick(later)
        row = app.automation.get(workflow["id"])
        assert row["next_run_at"] == pytest.approx(later + 300, abs=1) and app.automation.runs()[0]["trigger"] == "schedule"

    async def test_after_sleep_it_catches_up_once_or_says_it_was_missed(self, app):
        workflow = await app.automation.save("Daily", [{"tool": "clock"}], {"kind": "daily", "time": "09:00"})
        due = app.automation.get(workflow["id"])["next_run_at"]
        app.automation.tick(due + 2 * 3600)  # woke up two hours late
        assert app.automation.runs()[0]["status"] in ("running", "done")
        await finished(app, app.automation.runs()[0]["id"])
        due = app.automation.get(workflow["id"])["next_run_at"]
        app.automation.tick(due + 10 * 3600)
        assert app.automation.runs()[0]["status"] == "missed" and "asleep" in app.automation.runs()[0]["log"][0]["text"]

    async def test_a_late_reminder_still_comes(self, app):
        await use(app, "reminder_set", text="Call the bank", when="tomorrow 9:00")
        app.automation.tick(time.time() + 40 * 3600)
        assert app.automation.runs()[0]["status"] == "running"

    async def test_new_files(self, app):
        inbox = app.work / "inbox"
        inbox.mkdir()
        (inbox / "old.pdf").write_text("was here before")
        await app.automation.save("Bills", [{"tool": "notify", "args": {"text": "New bill: {name}"}}], {"kind": "file", "folder": str(inbox), "pattern": "*.pdf"})
        events = app.bus.subscribe("notification")
        look = app.automation._look_for_files
        look()
        (inbox / "bill.pdf").write_text("50 rupees")
        (inbox / "note.txt").write_text("x")
        (inbox / "half.pdf.crdownload").write_text("x")
        look()
        assert not app.automation.runs()  # it may still be growing
        look()
        async with asyncio.timeout(3):
            async for event in events:
                assert event.data["text"] == "New bill: bill.pdf"
                break
        events.close()
        look()
        await asyncio.sleep(0.05)
        assert len(app.automation.runs()) == 1

    async def test_everything_survives_a_restart(self, app, tmp_path):
        from jarvis.runtime import Jarvis

        await app.automation.save("Keep", [{"tool": "clock"}], {"kind": "daily", "time": "09:00"}, approve=True)
        slow = await app.automation.save("Slow", [{"wait_s": 60}], {"kind": "manual"})
        app.automation.start(slow["id"])
        app.db.execute("PRAGMA wal_checkpoint(FULL)")
        second = Jarvis(tmp_path / "jarvis-home", detect_hardware=False)
        second.db.nothing_runs()  # what start() does first
        try:
            assert {w["name"] for w in second.automation.list()} == {"Keep", "Slow"} and second.automation.runs()[0]["status"] == "interrupted"
        finally:
            second.db.close()


class TestAutomationAgent:
    async def test_request_in_words(self, app, fleet, approve):
        approve(True)
        steps = iter([{"tool": "workflow_create", "args": {"name": "Start work", "when": "every weekday at 9:00", "steps": [{"tool": "app_open", "args": {"name": "VS Code"}}, {"tool": "notify", "args": {"text": "Good morning"}}]}}, {"text": "Saved. It runs on weekdays at 9."}])
        fleet.brain = lambda model, body: next(steps)
        done, _ = await finish(app, "every weekday at 9 open vs code and say good morning")
        assert done["agent"] == "automation" and done["status"] == "done" and app.automation.list()[0]["when"] == "on weekdays at 09:00"

    async def test_change_and_delete(self, app, approve):
        approve(True)
        await app.automation.save("Water", [{"tool": "notify", "args": {"text": "Drink"}}], {"kind": "interval", "minutes": 30})
        assert (await use(app, "workflow_update", AGENT, workflow="water", when="every 2 hours")).ok and app.automation.list()[0]["when"] == "every 2 hours"
        assert (await use(app, "workflow_update", AGENT, workflow="water", enabled=False)).ok and app.automation.list()[0]["next_run_at"] is None
        assert "Water" in (await use(app, "workflow_list", AGENT)).content
        assert (await use(app, "workflow_delete", AGENT, workflow="Water")).ok and not app.automation.list()
