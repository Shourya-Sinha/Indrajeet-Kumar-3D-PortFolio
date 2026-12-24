"""Speed that the owner notices, measured. Limits are generous, so a slow CI machine passes but a real regression does not."""

import asyncio
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from jarvis.agents.intent import parse
from jarvis.api.server import WEB
from jarvis.config.settings import Settings

from .test_agents import finish

ROOT = Path(__file__).parents[1]


def median(values):
    return sorted(values)[len(values) // 2]


class TestLatency:
    async def test_direct_commands_are_immediate(self, app, record_property):
        took = []
        for _ in range(15):
            began = time.perf_counter()
            await finish(app, "what time is it")
            took.append((time.perf_counter() - began) * 1000)
            app.orchestrator._recent = ("", "", "", 0.0)
        record_property("direct command", f"{median(took):.0f} ms")
        assert median(took) < 150

    def test_understanding_a_sentence(self, record_property):
        """This runs before every request, also while the owner is waiting for a spoken answer."""
        texts = ["open vs code", "kal subah 9 baje yaad dilana ki meeting hai", "explain how the authentication of my project works and what could be improved " * 4, "x " * 550]
        parse(texts[0])
        took = []
        for text in texts * 5:
            began = time.perf_counter()
            parse(text)
            took.append((time.perf_counter() - began) * 1000)
        record_property("intent", f"median {median(took):.2f} ms, worst {max(took):.1f} ms")
        assert median(took) < 15 and max(took) < 120

    async def test_first_word_of_a_model_is_passed_on_at_once(self, app, fleet, record_property):
        fleet.scripts["g1"] = [{"text": "one two three four five six seven eight", "slow": 0.05}]
        events = app.bus.subscribe("run.")
        began = time.perf_counter()
        app.orchestrator.submit("tell me a joke")
        first = 0.0
        async for event in events:
            if event.type == "run.delta" and not first:
                first = (time.perf_counter() - began) * 1000
            if event.type == "run.finished":
                total = (time.perf_counter() - began) * 1000
                break
        events.close()
        record_property("first word", f"{first:.0f} ms, whole answer {total:.0f} ms")
        assert first < 400 and total > first + 200  # it streams; it does not wait for the end

    async def test_everyday_commands_do_not_wait_behind_a_long_answer(self, app, fleet):
        app.settings.update({"performance": {"max_concurrent_runs": 1}})
        fleet.scripts["g1"] = [{"text": "word " * 60, "slow": 0.05}]
        app.orchestrator.submit("tell me a long story")
        await asyncio.sleep(0.1)
        began = time.perf_counter()
        done, _ = await finish(app, "what time is it")
        assert done["status"] == "done" and time.perf_counter() - began < 1
        app.orchestrator.cancel_all()

    async def test_stop_is_immediate(self, app, fleet):
        fleet.scripts["g1"] = [{"text": "word " * 200, "slow": 0.05}]
        run = app.orchestrator.submit("tell me a long story")
        await asyncio.sleep(0.3)
        began = time.perf_counter()
        app.estop.trigger("test")
        async with asyncio.timeout(3):
            while run.status not in ("cancelled", "failed"):
                await asyncio.sleep(0.005)
        assert time.perf_counter() - began < 0.5


class TestVolume:
    async def test_search_in_a_large_memory(self, app, record_property):
        app.settings.update({"memory": {"embeddings": False}})
        with app.db.tx() as conn:
            for i in range(8000):
                text = f"Note {i} about {'tea' if i % 400 == 0 else 'work'} and project {i % 90}"
                conn.execute("INSERT INTO memories(id,kind,scope,title,content,tags,source,pinned,sensitive,created_at,updated_at) VALUES(?,?,?,?,?,?,?,0,0,1,1)", (f"m{i}", "fact", "", "", text, "[]", "owner"))
                conn.execute("INSERT INTO memories_fts(id,title,content,tags) VALUES(?,?,?,?)", (f"m{i}", "", text, ""))
        began = time.perf_counter()
        found = await app.memory.search("tea")
        took = (time.perf_counter() - began) * 1000
        record_property("memory search in 8000", f"{took:.0f} ms")
        assert found and all("tea" in m["content"] for m in found) and took < 400

    async def test_index_of_a_large_project(self, app, record_property):
        root = app.work / "big"
        for i in range(1200):
            folder = root / f"pkg{i % 40}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"mod{i}.py").write_text("\n".join(f"def func_{i}_{n}(a, b):\n    return a + b * {n}\n" for n in range(12)))
        (root / "requirements.txt").write_text("")
        project = await app.projects.open(str(root))
        first = await app.projects.fresh(project["id"], force=True) or {"ms": 0}
        again = await app.projects.fresh(project["id"], force=True)
        began = time.perf_counter()
        hits = app.projects.index.text(project["id"], "func_777_3")
        search = (time.perf_counter() - began) * 1000
        record_property("project of 1200 files", f"first {first['ms']} ms, unchanged {again['ms']} ms, search {search:.0f} ms")
        assert hits and again["changed"] == 0 and again["ms"] < 3000 and search < 1500

    async def test_many_events_do_not_block(self, app):
        """A program that prints a lot must not slow the rest down, and a slow panel must not hold anything up."""
        slow = app.bus.subscribe(maxsize=200)
        began = time.perf_counter()
        for i in range(20_000):
            app.bus.publish("tool.output", call_id="x", text=f"line {i}")
        assert time.perf_counter() - began < 2.5 and slow.dropped > 0
        slow.close()

    async def test_no_more_work_at_once_than_allowed(self, app, fleet):
        app.settings.update({"performance": {"max_concurrent_runs": 2}})
        fleet.scripts["g1"] = [{"text": "a b c d " * 40, "slow": 0.05}]

        async def most():
            top = 0
            for _ in range(25):
                await asyncio.sleep(0.02)
                top = max(top, sum(r.status == "running" for r in app.orchestrator.runs.values()))
            return top

        for i in range(9):
            app.orchestrator.submit(f"tell me story number {i}", conversation_id=None)
        assert await most() == 2
        app.settings.update({"performance": {"max_concurrent_runs": 5}})  # counts at once, also for those already waiting
        assert await most() == 5
        app.orchestrator.cancel_all()
        await asyncio.sleep(0.1)
        fleet.scripts["g1"] = [{"text": "Free again."}]
        done, _ = await finish(app, "tell me something new")
        assert done["text"] == "Free again."


class TestWarmUp:
    async def test_local_model_is_loaded_when_wanted(self, app, fleet):
        await app._warm_up()
        assert fleet.loaded == ["qwen-test:4b"]

    async def test_a_missing_ollama_is_no_problem(self, app):
        await app._warm_up()


def test_start_time_and_memory(tmp_path, record_property):
    """A fresh process: how long until it could answer, and how much memory it takes when idle."""
    code = "import time,sys,asyncio; t=time.perf_counter(); from jarvis.runtime import Jarvis; from jarvis.api.server import create_app\nasync def main():\n    a=Jarvis(sys.argv[1]); create_app(a, manage=False); await a.start(); print(round((time.perf_counter()-t)*1000), flush=True); await asyncio.sleep(1.5); import psutil; p=psutil.Process(); print(round(p.memory_info().rss/1048576), flush=True); p.cpu_percent(); await asyncio.sleep(2); print(p.cpu_percent(), flush=True); await a.stop()\nasyncio.run(main())"
    import os

    done = subprocess.run([sys.executable, "-c", code, str(tmp_path / "h")], capture_output=True, text=True, timeout=90, check=False, env={**os.environ, "JARVIS_SECRETS": "file"})
    assert done.returncode == 0, done.stderr[-1500:]
    start, memory, cpu = (float(x) for x in done.stdout.split()[:3])
    record_property("start", f"{start:.0f} ms, {memory:.0f} MB, idle processor {cpu:.1f}%")
    assert start < 15_000 and memory < 350 and cpu < 15


@pytest.mark.skipif(not (WEB / "index.html").is_file(), reason="needs the built control panel")
def test_panel_is_small(record_property):
    script = sum(f.stat().st_size for f in WEB.rglob("*.js"))
    record_property("panel", f"{script / 1000:.0f} KB of script")
    assert script < 700_000


def test_every_setting_is_used():
    """A setting that nothing reads would be a control without a function."""
    code = "\n".join(p.read_text(encoding="utf-8") for folder, kind in ((ROOT / "jarvis", "*.py"), (ROOT / "ui" / "src", "*.ts*")) for p in folder.rglob(kind) if p.name != "settings.py" or "ui" in p.parts)
    unused = []

    def walk(model, path):
        for name, field in model.model_fields.items():
            if hasattr(field.annotation, "model_fields"):
                walk(field.annotation, [*path, name])
            elif not re.search(rf"(?:\.|\?\.|\"|\b){name}\b", code):
                unused.append(".".join([*path, name]))

    walk(Settings, [])
    assert not unused


def test_no_tool_blocks_on_its_schema(tmp_path):
    from jarvis.runtime import Jarvis

    app = Jarvis(tmp_path / "h", detect_hardware=False)
    try:
        began = time.perf_counter()
        total = sum(len(json.dumps(t.describe(app))) for t in app.tools.all())
        assert total > 10_000 and time.perf_counter() - began < 3
    finally:
        app.db.close()

