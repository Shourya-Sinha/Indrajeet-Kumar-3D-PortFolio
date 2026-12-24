"""Adapters, routing, quota handling, fallback and model management, against mock servers only."""

import asyncio
import time

import pytest

from jarvis.providers.router import AllModelsFailed, next_reset
from jarvis.providers.types import (
    Call,
    ChatRequest,
    Delta,
    Done,
    Message,
    Reset,
    ToolCall,
    ToolSpec,
    Using,
    estimate_tokens,
    fit_messages,
    message_tokens,
    parse_duration,
)
from jarvis.security.permissions import Requester
from jarvis.tools.base import Image

WHO = Requester("agent:test", run_id="run_1")
TOOL = ToolSpec("file_read", "Read a file", {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]})


async def ask(app, text="hi", role="chat", messages=None, tools=None, who=WHO, memory=None):
    out = {"text": "", "calls": [], "used": [], "resets": 0, "done": None, "meta": {}}
    request = ChatRequest(messages or [Message("system", "be brief"), Message("user", text)], tools or [])
    async for event in app.router.stream(request, role, who, memory):
        if isinstance(event, Delta):
            out["text"] += event.text
        elif isinstance(event, Call):
            out["calls"].append(event.call)
        elif isinstance(event, Using):
            out["used"].append(event)
        elif isinstance(event, Reset):
            out["text"], out["resets"] = "", out["resets"] + 1
        elif isinstance(event, Done):
            out["done"] = event
    return out


def only(app, *ids):
    models = [m.model_dump(mode="json") for m in app.settings.current.models]
    for m in models:
        m["enabled"] = m["id"] in ids
    app.settings.update({"models": models})


def add_claude(app, fleet):
    app.secrets.set("provider:claude", "good-key-123456")
    s = app.settings.current.model_dump(mode="json")
    s["providers"].append({"id": "claude", "name": "Claude", "kind": "anthropic", "base_url": f"{fleet.url}/anthropic"})
    s["models"].append({"id": "claude/c1", "provider": "claude", "model": "c1"})
    app.settings.update({"providers": s["providers"], "models": s["models"]})


class TestAdapters:
    @pytest.mark.parametrize("model", ["gem/g1", "fast/f1", "ollama/qwen-test:4b", "claude/c1"])
    async def test_text_tool_call_and_tool_result_round_trip(self, app, fleet, model):
        add_claude(app, fleet)
        only(app, model)
        name = model.split("/", 1)[1]
        fleet.scripts[name] = [{"text": "Let me look. ", "tool": "file_read", "args": {"path": "a b.txt"}}, {"text": "It says नमस्ते"}]
        first = await ask(app, tools=[TOOL])
        assert first["text"] == "Let me look. " and first["calls"][0].args == {"path": "a b.txt"} and first["done"].usage.tokens_in
        history = [Message("system", "s"), Message("user", "read it"), Message("assistant", first["text"], first["calls"]), Message("tool", "नमस्ते", call_id=first["calls"][0].id, tool_name="file_read")]
        second = await ask(app, messages=history, tools=[TOOL])
        assert second["text"] == "It says नमस्ते"
        assert "नमस्ते" in str(fleet.requests[-1]["body"])

    async def test_json_tool_mode_for_models_without_native_tools(self, app, fleet):
        only(app, "ollama/qwen-test:4b")
        app.models.update_model("ollama/qwen-test:4b", {"tools": "json"})
        fleet.scripts["qwen-test:4b"] = [{"text": '{"tool": "file_read", "args": {"path": "x"}}'}, {"text": "plain answer"}]
        first = await ask(app, tools=[TOOL])
        assert first["calls"][0].name == "file_read" and first["text"] == ""
        assert "tools" not in fleet.requests[-1]["body"] and "file_read(path: string)" in str(fleet.requests[-1]["body"])
        assert (await ask(app, tools=[TOOL]))["text"] == "plain answer"

    @pytest.mark.parametrize(
        ("model", "marker"),
        [("gem/g1", "inlineData"), ("fast/f1", "data:image/png;base64,iVBORw=="), ("ollama/qwen-test:4b", "'images': ['iVBORw==']"), ("claude/c1", "'media_type': 'image/png'")],
    )
    async def test_images_reach_each_protocol(self, app, fleet, model, marker):
        add_claude(app, fleet)
        only(app, model)
        app.models.update_model(model, {"vision": True, "roles": ["chat", "vision"]})
        result = await ask(app, role="vision", messages=[Message("user", "what is this", images=[Image(b"\x89PNG"[:4] + b"", "image/png")])])
        assert result["used"][0].model_id == model and marker in str(fleet.requests[-1]["body"])

    async def test_server_that_rejects_an_optional_field(self, app, fleet):
        only(app, "fast/f1")
        fleet.scripts["f1"] = [{"reject": "stream_options", "text": "ok"}]
        assert (await ask(app))["text"] == "ok"
        assert (await ask(app))["text"] == "ok"
        assert fleet.count("f1") == 3  # learned once, then right the first time

    async def test_thinking_without_an_answer_is_retried_without_thinking(self, app, fleet):
        only(app, "ollama/qwen-test:4b")
        fleet.scripts["qwen-test:4b"] = [{"empty": True}, {"text": "now it answers"}]
        assert (await ask(app))["text"] == "now it answers"
        assert fleet.requests[-1]["body"]["think"] is False

    async def test_keys_never_appear_in_logs_or_events(self, app, fleet):
        await ask(app)
        dump = str(app.audit.search(limit=1000)) + str(app.bus.since(0)) + app.paths.settings.read_text()
        assert "good-key-123456" not in dump

    def test_durations(self):
        assert parse_duration("2m59.5s") == 179.5 and parse_duration("120ms") == 0.12 and parse_duration("7") == 7.0 and parse_duration("x") is None


class TestScenarios:
    """The fallback scenarios from the specification, in order."""

    async def test_1_first_cloud_answers(self, app, fleet):
        result = await ask(app)
        assert result["used"][-1].model_id == "gem/g1" and fleet.count("f1") == 0

    async def test_2_and_3_daily_quota_moves_to_the_next_cloud_and_is_remembered(self, app, fleet):
        fleet.scripts["g1"] = [{"daily": True}]
        result = await ask(app)
        assert result["used"][-1].model_id == "fast/f1" and "daily limit" in result["used"][-1].reason
        assert app.router.health("gem/g1").status == "quota"
        assert app.router.health("gem/g1").until == pytest.approx(next_reset(app.settings.current.provider("gem")), abs=5)
        await ask(app)
        assert fleet.count("g1") == 1  # not asked again today

    async def test_4_and_5_all_clouds_fail_then_ollama_answers(self, app, fleet):
        fleet.scripts["g1"] = [{"status": 503}]
        fleet.scripts["f1"] = [{"credit": True}]
        result = await ask(app)
        assert result["used"][-1].model_id == "ollama/qwen-test:4b" and result["text"]

    async def test_6_everything_down_gives_one_clear_error(self, app, fleet):
        fleet.scripts["g1"] = [{"daily": True}]
        fleet.scripts["f1"] = [{"credit": True}]
        providers = [p.model_dump(mode="json") for p in app.settings.current.providers]
        providers[2]["base_url"] = "http://127.0.0.1:9"
        app.settings.update({"providers": providers})
        with pytest.raises(AllModelsFailed) as failure:
            await ask(app)
        text = str(failure.value)
        assert "Gem One" in text and "no credit" in text and "Is it running?" in text and len(failure.value.attempts) == 3

    async def test_7_model_replaced_without_code_changes(self, app, fleet):
        fleet.installed.append("other:7b")
        app.settings.update({"routing": {"local_only": True}, "roles": {"chat": {"chain": ["ollama/qwen-test:4b"]}}})
        new = app.models.replace_model("ollama/qwen-test:4b", "other:7b")
        assert (await ask(app))["used"][-1].model_id == new == "ollama/other:7b"
        assert app.settings.current.roles["chat"].chain == [new]


class TestQuotaAndRetries:
    async def test_a_local_model_is_ready_only_when_it_is_there(self, app, fleet):
        """On the first start nothing is downloaded yet, and nobody should be told otherwise."""
        def shown(model_id="ollama/qwen-test:4b"):
            return next((m["state"], m["why"]) for m in app.router.overview() if m["id"] == model_id)

        assert shown()[0] == "untried" and shown("gem/g1") == ("untried", "Not used yet")
        await app.router.look_at_local(0)
        assert shown() == ("ready", "")
        fleet.installed = []
        await app.router.look_at_local(0)
        assert shown()[0] == "unavailable" and "not downloaded yet" in shown()[1]
        fleet.installed = ["qwen-test:4b"]  # the owner typed `ollama pull` in a terminal
        app.router._looked = -1000
        text, using = await app.router.complete(ChatRequest([Message("user", "hi", private="your files")]), "chat", WHO, {"local_only": True})
        assert text == "hello from qwen-test:4b" and shown() == ("ready", "")
        app.settings.update({"providers": [{**p.model_dump(), **({"base_url": "http://127.0.0.1:9"} if p.id == "ollama" else {})} for p in app.settings.current.providers]})
        await app.router.look_at_local(0)
        assert shown()[0] == "unavailable" and "Is it running?" in shown()[1]

    async def test_one_failure_is_not_an_exhausted_quota(self, app, fleet):
        fleet.scripts["g1"] = [{"status": 500}, {"text": "back"}]
        result = await ask(app)
        assert result["text"] == "back" and result["used"][-1].model_id == "gem/g1" and fleet.count("g1") == 2
        assert app.router.health("gem/g1").status == "ok"

    async def test_retries_are_bounded(self, app, fleet):
        fleet.scripts["g1"] = [{"status": 500}]
        await ask(app)
        assert fleet.count("g1") == 1 + app.settings.current.routing.max_retries

    async def test_short_rate_limit_waits_long_one_moves_on(self, app, fleet):
        fleet.scripts["g1"] = [{"minute": 0.1}, {"text": "after a short wait"}]
        assert (await ask(app))["text"] == "after a short wait"
        fleet.requests.clear()
        fleet.scripts["g1"] = [{"minute": 40}]
        result = await ask(app)
        assert result["used"][-1].model_id == "fast/f1" and fleet.count("g1") == 1
        health = app.router.health("gem/g1")
        assert health.status == "cooling" and 30 < health.until - time.time() <= 40

    async def test_recovers_after_the_wait(self, app, fleet):
        fleet.scripts["g1"] = [{"minute": 40}, {"text": "back"}]
        await ask(app)
        app.router._health["gem/g1"].until = time.time() - 1
        assert (await ask(app))["used"][-1].model_id == "gem/g1"

    async def test_without_auto_recovery_it_waits_for_the_owner(self, app, fleet):
        app.settings.update({"routing": {"auto_recover": False}})
        fleet.scripts["g1"] = [{"minute": 40}, {"text": "back"}]
        await ask(app)
        assert app.router.health("gem/g1").until is None and app.router.health("gem/g1").blocked()
        app.router.reset("gem/g1")
        assert (await ask(app))["used"][-1].model_id == "gem/g1"

    async def test_wrong_key_blocks_the_provider_until_it_changes(self, app, fleet):
        app.secrets.set("provider:gem", "bad-key-999999")
        app.router.forget("gem")
        result = await ask(app)
        assert result["used"][-1].model_id == "fast/f1" and app.router.health("provider:gem").status == "auth"
        app.models.update_provider("gem", {"key": "good-key-123456"})
        assert (await ask(app))["used"][-1].model_id == "gem/g1"

    async def test_state_survives_a_restart(self, app, fleet):
        from jarvis.providers.router import ModelRouter

        fleet.scripts["g1"] = [{"daily": True}]
        await ask(app)
        again = ModelRouter(app)
        assert again.health("gem/g1").status == "quota" and again.health("gem/g1").blocked()
        await again.close()

    async def test_own_daily_limit_stops_before_the_request(self, app, fleet):
        app.models.update_model("gem/g1", {"daily_request_limit": 1})
        await ask(app)
        result = await ask(app)
        assert result["used"][-1].model_id == "fast/f1" and fleet.count("g1") == 1 and "you set" in result["used"][-1].reason

    def test_daily_limit_is_not_confused_with_the_one_per_minute(self, app, fleet):
        """Groq counts x-ratelimit-*-requests per day; SambaNova counts them per minute and has a second set for the day."""
        import time

        import httpx

        adapter, seen = app.router.adapter(app.settings.current.provider("fast")), []
        adapter.on_quota = seen.append
        adapter._read_limits("m", httpx.Headers({"x-ratelimit-limit-requests": "20", "x-ratelimit-remaining-requests": "19", "x-ratelimit-reset-requests": "60", "x-ratelimit-limit-requests-day": "20", "x-ratelimit-remaining-requests-day": "7", "x-ratelimit-reset-requests-day": str(int(time.time()) + 3600)}))
        adapter._read_limits("m", httpx.Headers({"x-ratelimit-limit-requests": "100", "x-ratelimit-remaining-requests": "42", "x-ratelimit-reset-requests": "2h"}))
        assert [(q["remaining"], q["limit"]) for q in seen] == [(7, 20), (42, 100)] and all(3000 < q["reset_at"] - time.time() < 7300 for q in seen)

    async def test_ledger_and_official_quota(self, app, fleet):
        only(app, "fast/f1")
        await ask(app)
        await ask(app)
        row = next(m for m in app.router.overview() if m["id"] == "fast/f1")
        assert row["used_today"]["requests"] == 2 and row["used_today"]["tokens"] == 36
        assert row["official_quota"]["remaining"] == 98 and row["official_quota"]["source"] == "response headers"


class TestStreamFailures:
    async def test_broken_stream_restarts_on_the_next_provider_without_leftovers(self, app, fleet):
        app.settings.update({"routing": {"max_retries": 0}})
        fleet.scripts["g1"] = [{"text": "half an ans", "drop": True}]
        fleet.scripts["f1"] = [{"text": "a whole answer"}]
        result = await ask(app)
        assert result["text"] == "a whole answer" and result["resets"] == 1

    async def test_switch_in_the_middle_of_tool_use_keeps_the_state(self, app, fleet):
        """Gemini calls a tool, then runs out of quota; the next provider gets the result."""
        fleet.scripts["g1"] = [{"tool": "file_read", "args": {"path": "x"}}, {"daily": True}]
        first = await ask(app, tools=[TOOL])
        history = [Message("user", "read x"), Message("assistant", "", first["calls"]), Message("tool", "the content", call_id=first["calls"][0].id, tool_name="file_read")]
        second = await ask(app, messages=history, tools=[TOOL])
        assert second["used"][-1].model_id == "fast/f1" and "the content" in str(fleet.requests[-1]["body"])

    async def test_tool_calls_from_another_model_are_accepted_by_gemini(self, app, fleet):
        foreign = ToolCall("c1", "file_read", {"path": "x"}, {"tag": "fast/f1"})
        history = [Message("user", "read x"), Message("assistant", "", [foreign]), Message("tool", "content", call_id="c1", tool_name="file_read")]
        assert (await ask(app, messages=history, tools=[TOOL]))["used"][-1].model_id == "gem/g1"

    async def test_cancelling_stops_the_request(self, app, fleet):
        only(app, "ollama/qwen-test:4b")
        fleet.scripts["qwen-test:4b"] = [{"text": "word " * 200, "slow": 0.05}]
        task = asyncio.create_task(ask(app))
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 1)
        assert not app.router._local.locked()

    async def test_silent_provider_times_out(self, app, fleet):
        app.models.update_model("gem/g1", {"timeout_s": 1})
        app.settings.update({"routing": {"max_retries": 0}})
        fleet.scripts["g1"] = [{"status": 500}]
        fleet.scripts["f1"] = [{"text": "late", "slow": 3}]
        app.models.update_model("fast/f1", {"timeout_s": 1})
        result = await ask(app)
        assert result["used"][-1].model_id == "ollama/qwen-test:4b" and "nothing for 1 s" in result["used"][-1].reason


class TestPrivacy:
    def private(self):
        return [Message("user", "summarize"), Message("tool", "salary: 5", call_id="c", tool_name="file_read", private="the file pay.txt")]

    async def test_declined_sharing_stays_local(self, app, fleet, approve):
        approve(False)
        result = await ask(app, messages=self.private())
        assert result["used"][-1].locality == "local" and fleet.count("g1") == 0 and fleet.count("f1") == 0
        row = app.db.one("SELECT * FROM approvals")
        assert "the file pay.txt" in row["summary"] and "Gem" in row["summary"]

    async def test_approved_sharing_asks_once_per_task(self, app, fleet, approve):
        approve(True)
        memory = {}
        for _ in range(2):
            assert (await ask(app, messages=self.private(), memory=memory))["used"][-1].model_id == "gem/g1"
        assert app.db.scalar("SELECT COUNT(*) FROM approvals") == 1

    async def test_deny_setting_never_asks(self, app, fleet):
        app.settings.update({"routing": {"private_data_to_cloud": "deny"}})
        assert (await ask(app, messages=self.private()))["used"][-1].locality == "local"
        assert app.db.scalar("SELECT COUNT(*) FROM approvals") == 0

    async def test_local_only_mode(self, app, fleet):
        app.settings.update({"routing": {"local_only": True}})
        assert (await ask(app))["used"][-1].locality == "local"
        assert fleet.count("g1") + fleet.count("f1") == 0

    @pytest.mark.parametrize("disguised", [False, True])
    async def test_ollama_cloud_models_never_count_as_local(self, app, fleet, disguised):
        """Ollama relays some models to its own servers through the same local address."""
        name = "my-helper" if disguised else "big:120b-cloud"
        fleet.installed.append(name)
        fleet.remote[name] = "https://ollama.com:443"
        app.models.add_model("ollama", name, roles=["chat"], priority=1)
        # Private data: the owner is asked, or with "deny" the truly local model answers.
        app.settings.update({"routing": {"private_data_to_cloud": "deny"}})
        assert (await ask(app, messages=self.private()))["used"][-1].model_id == "ollama/qwen-test:4b"
        # Local-only mode, even for text that is not private.
        app.settings.update({"routing": {"local_only": True}})
        assert (await ask(app))["used"][-1].model_id == "ollama/qwen-test:4b"
        assert fleet.count(name) == 0
        shown = next(m for m in app.router.overview() if m["model"] == name)
        assert shown["locality"] == "cloud"

    def test_a_public_address_is_never_local(self, app, fleet):
        from jarvis.config.settings import ModelConfig, ProviderConfig

        model = ModelConfig(id="x/m", provider="x", model="m")
        for url, expected in (("https://api.example.com/v1", "cloud"), ("http://8.8.8.8:1234", "cloud"), ("http://192.168.1.20:11434", "local"), ("http://localhost:1234/v1", "local"), ("http://[::1]:1", "local"), ("http://gaming-pc:11434", "local")):
            assert app.router.locality(ProviderConfig(id="x", name="X", kind="openai", base_url=url, locality="local"), model) == expected, url

    async def test_background_work_never_asks_and_never_leaves_the_computer(self, app, fleet):
        assert (await ask(app, messages=self.private(), memory={"local_only": True}))["used"][-1].locality == "local"
        assert app.db.scalar("SELECT COUNT(*) FROM approvals") == 0

    async def test_manual_mode_uses_only_the_chosen_model(self, app, fleet):
        app.settings.update({"routing": {"mode": "manual", "manual_model": "fast/f1", "max_retries": 0}})
        assert (await ask(app))["used"][-1].model_id == "fast/f1"
        fleet.scripts["f1"] = [{"status": 500}]
        with pytest.raises(AllModelsFailed):
            await ask(app)

    async def test_no_vision_model_is_a_clear_error(self, app, fleet):
        app.models.update_model("gem/g1", {"vision": False})
        with pytest.raises(AllModelsFailed, match="see images"):
            await ask(app, messages=[Message("user", "x", images=[Image(b"1")])], role="vision")


class TestTrimming:
    def test_keeps_calls_with_results_and_the_last_question(self):
        old = [Message("user", "old " * 400), Message("assistant", "", [ToolCall("1", "t", {})]), Message("tool", "r " * 400, call_id="1"), Message("assistant", "done")]
        now = [Message("user", "the question"), Message("assistant", "", [ToolCall("2", "t", {})]), Message("tool", "z " * 6000, call_id="2")]
        fitted = fit_messages([Message("system", "sys"), *old, *now], 1200)
        assert sum(map(message_tokens, fitted)) <= 1300
        assert fitted[0].role == "system" and any(m.text == "the question" for m in fitted)
        ids = {c.id for m in fitted for c in m.tool_calls}
        assert ids == {m.call_id for m in fitted if m.role == "tool"}

    def test_hindi_counts_more(self):
        assert estimate_tokens("नमस्ते दुनिया") > estimate_tokens("hello world!!")


class TestManager:
    async def test_add_test_and_remove_a_provider(self, app, fleet):
        pid = app.models.add_provider("openai-compatible", key="good-key-123456", name="My API", base_url=f"{fleet.url}/mine/v1")
        assert pid == "my-api" and (await app.models.check_provider(pid))["ok"]
        listing = await app.models.remote_models(pid)
        assert listing[0]["id"] == "alpha" and listing[0]["free"]
        model = app.models.add_model(pid, "alpha", roles=["chat"])
        fleet.scripts["alpha"] = [{"tool": "get_code"}]
        result = await app.models.test(model)
        assert result["ok"] and result["tools"] and result["ttft_ms"] >= 0
        app.models.remove_provider(pid)
        assert not app.secrets.has(f"provider:{pid}") and app.settings.current.model(model) is None

    async def test_wrong_key_is_reported(self, app, fleet):
        pid = app.models.add_provider("openai-compatible", key="nope-nope-nope", name="Bad", base_url=f"{fleet.url}/bad/v1")
        assert (await app.models.check_provider(pid))["error_kind"] == "auth"

    async def test_download_registers_the_model_from_what_ollama_reports(self, app, fleet):
        fleet.capabilities["see:2b"] = ["completion", "vision"]
        sub = app.bus.subscribe("model.download")
        job = app.models.pull("see:2b")
        while app.models.jobs[job]["status"] == "running":
            await asyncio.sleep(0.01)
        assert app.models.jobs[job]["status"] == "done" and (await sub.get()).data["name"] == "see:2b"
        model = app.settings.current.model("ollama/see:2b")
        assert model.vision and model.tools == "json" and "vision" in model.roles

    async def test_failed_download_says_why(self, app, fleet):
        job = app.models.pull("missing")
        while app.models.jobs[job]["status"] == "running":
            await asyncio.sleep(0.01)
        assert app.models.jobs[job]["status"] == "failed" and "does not exist" in app.models.jobs[job]["message"]

    async def test_local_status_when_ollama_is_off(self, app):
        providers = [p.model_dump(mode="json") for p in app.settings.current.providers]
        providers[0]["base_url"] = "http://127.0.0.1:9"
        app.settings.update({"providers": providers})
        status = await app.models.local_status()
        assert status["configured"] and not status["running"] and "Is it running?" in status["error"]

    async def test_missing_local_model_names_the_fix(self, app, fleet):
        only(app, "ollama/qwen-test:4b")
        fleet.installed.clear()
        with pytest.raises(AllModelsFailed, match="Download it"):
            await ask(app)

    async def test_embeddings_stay_local_by_default(self, app, fleet):
        models = [m.model_dump(mode="json") for m in app.settings.current.models]
        app.settings.update({"models": [*models, {"id": "fast/e", "provider": "fast", "model": "e", "roles": ["embedding"]}]})
        assert await app.router.embed(["x"]) is None
        app.models.add_model("ollama", "qwen-test:4b-e", roles=["embedding"])
        fleet.installed.append("qwen-test:4b-e")
        vectors, used = await app.router.embed(["tea", "java"])
        assert used == "ollama/qwen-test:4b-e" and len(vectors) == 2

    async def test_stopping_a_download(self, app, fleet):
        job = app.models.pull("huge:70b")
        while not app.models.jobs[job]["total"]:
            await asyncio.sleep(0.01)
        app.models.cancel_pull(job)
        while app.models.jobs[job]["status"] == "running":
            await asyncio.sleep(0.01)
        assert app.models.jobs[job]["status"] == "cancelled" and app.settings.current.model("ollama/huge:70b") is None

    async def test_load_unload_and_delete_a_local_model(self, app, fleet):
        await app.models.load_local("ollama/qwen-test:4b")
        assert fleet.loaded == ["qwen-test:4b"]
        status = await app.models.local_status()
        assert status["running"] and status["loaded"][0]["name"] == "qwen-test:4b" and status["models"][0]["cloud"] is False
        await app.models.unload_local("qwen-test:4b")
        assert fleet.loaded == []
        await app.models.delete_local("qwen-test:4b")
        assert fleet.installed == [] and app.settings.current.model("ollama/qwen-test:4b") is None

    async def test_a_model_that_does_not_fit_in_memory_is_refused(self, app, fleet):
        only(app, "ollama/qwen-test:4b")
        fleet.sizes["qwen-test:4b"] = 10**15  # a petabyte
        with pytest.raises(AllModelsFailed, match="free memory"):
            await ask(app)
        assert fleet.count("qwen-test:4b") == 0
        fleet.sizes["qwen-test:4b"] = 1000
        app.router._sizes.clear()
        assert (await ask(app))["text"]  # and it is not blocked afterwards

    async def test_another_loaded_model_is_unloaded_first_when_memory_is_short(self, app, fleet):
        only(app, "ollama/qwen-test:4b")
        fleet.sizes["qwen-test:4b"] = 10**15
        fleet.loaded = ["other:7b"]
        fleet.installed.append("other:7b")
        with pytest.raises(AllModelsFailed):
            await ask(app)
        assert ("generate", "other:7b") in fleet.calls and fleet.loaded == []

    async def test_cloud_transcription(self, app, fleet):
        provider = app.settings.current.provider("fast")
        result = await app.router.adapter(provider).transcribe("whisper-x", b"RIFF" + b"0" * 40, "hi")
        assert result["text"] == "open vs code" and fleet.requests[-1]["body"]["bytes"] == 44

    async def test_openrouter_reports_its_own_free_quota(self, app, fleet):
        pid = app.models.add_provider("openrouter", key="good-key-123456", with_suggested=False)
        app.models.update_provider(pid, {"base_url": f"{fleet.url}/router/v1"})
        checked = await app.models.check_provider(pid)
        assert checked["ok"] and checked["quota"]["remaining"] == 38 and checked["quota"]["limit"] == 50
