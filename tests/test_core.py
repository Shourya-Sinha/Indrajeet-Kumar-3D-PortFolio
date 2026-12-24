"""Settings, secrets, storage, events, audit and child processes."""

import asyncio
import json
import sys

import psutil
import pytest

from jarvis.config.secrets import SecretStore
from jarvis.config.settings import SettingsStore, migrate
from jarvis.core.db import Database
from jarvis.core.process import ProcessRunner, clean_env
from jarvis.runtime import Jarvis
from jarvis.security.permissions import Requester

PY = sys.executable


class TestSettings:
    def test_first_start_uses_the_data_file(self, core):
        settings = core.settings.current
        assert settings.models and settings.models[0].provider == "ollama"
        assert settings.permissions.critical == "ask" and settings.permissions.elevated == "ask"

    def test_update_survives_restart(self, core):
        core.settings.update({"owner": {"name": "Asha"}, "permissions": {"overrides": {"file_read": "ask"}}})
        again = SettingsStore(core.paths.settings).current
        assert again.owner.name == "Asha" and again.permissions.overrides == {"file_read": "ask"}

    def test_invalid_update_changes_nothing(self, core):
        with pytest.raises(ValueError):
            core.settings.update({"permissions": {"critical": "allow"}})  # critical can never be automatic
        assert core.settings.current.permissions.critical == "ask"

    def test_damaged_file_recovers_the_previous_copy(self, core):
        core.settings.update({"owner": {"name": "First"}})
        core.settings.update({"owner": {"name": "Second"}})
        core.paths.settings.write_text("{ not json")
        store = SettingsStore(core.paths.settings)
        assert store.current.owner.name == "First" and store.recovered_from
        assert core.paths.settings.with_suffix(".broken.json").exists()

    def test_migration_chain(self):
        steps = {1: lambda d: {**d, "a": 1}, 2: lambda d: {**d, "b": d["a"] + 1}}
        assert migrate({"version": 1}, steps, 3) == {"version": 3, "a": 1, "b": 2}
        with pytest.raises(ValueError):
            migrate({"version": 1}, {}, 2)

    def test_no_credentials_in_the_settings_file(self, core):
        core.secrets.set("provider:x", "sk-test-abcdefghijklmnopqrstuvwxyz")
        assert "sk-test" not in core.paths.settings.read_text()


class TestSecrets:
    def test_vault_is_encrypted_and_persistent(self, core):
        core.secrets.set("provider:gemini", "AIzaSyExampleExampleExampleExample1234")
        raw = (core.paths.home / "vault.bin").read_bytes()
        assert b"AIza" not in raw
        assert SecretStore(core.paths.home, "file").get("provider:gemini").startswith("AIza")

    def test_redaction_of_known_and_shaped_values(self, core):
        core.secrets.set("provider:custom", "plain-looking-value-99")
        text = core.secrets.redact("a plain-looking-value-99 b ghp_" + "a" * 36 + " c")
        assert "plain-looking" not in text and "ghp_" not in text and text.startswith("a ") and text.endswith(" c")


    @pytest.mark.parametrize("key", ["gsk_" + "aB3" * 17, "xai-" + "aB3" * 20, "tvly-dev-" + "aB3" * 10, "nvapi-" + "aB3" * 20, "glpat-" + "aB3" * 7, "npm_" + "aB3" * 12, "pypi-" + "aB3" * 30, "sk-ant-api03-" + "aB3" * 20, "csk-" + "aB3" * 12, "sk_live_" + "aB3" * 8, "sn-" + "aB3" * 12])
    def test_shapes_of_keys(self, core, key):
        assert core.secrets.contains_secret(f"key = {key}") and key not in core.secrets.redact(f"x {key} y")

    async def test_keys_are_known_from_the_start(self, tmp_path):
        """A key without a special shape can only be masked when JARVIS knows it."""
        first = Jarvis(tmp_path, detect_hardware=False)
        first.secrets.set("search:brave", "BSAplainvalue77")
        first.db.close()
        second = Jarvis(tmp_path, detect_hardware=False)
        await second.start()
        assert second.secrets.redact("BSAplainvalue77") != "BSAplainvalue77"
        await second.stop()

    async def test_no_record_keeps_a_key(self, app, approve):
        key = "ghp_" + "a1B2" * 9
        approve(False)
        who = Requester("agent:file", run_id="r")
        await app.executor.execute("file_write", {"path": "a.txt", "content": f"token {key}"}, who)
        await app.executor.execute("terminal_run", {"command": f"curl -H 'X: {key}' https://a.example"}, who)
        await app.executor.execute("file_search", {"query": key}, who)
        rows = {t: app.db.query(f"SELECT * FROM {t}") for t in ("tool_calls", "approvals", "audit")}
        assert all(rows.values()) and key not in str(rows)
        for call in rows["tool_calls"]:
            json.loads(call["args"])  # still what the panel can read


class TestDatabase:
    def test_reopen_keeps_data_and_schema(self, tmp_path):
        db = Database(tmp_path / "a.db")
        db.kv_set("x", {"n": 1})
        db.close()
        db = Database(tmp_path / "a.db")
        assert db.kv_get("x") == {"n": 1}

    def test_backup_and_restore(self, tmp_path):
        db = Database(tmp_path / "a.db")
        db.kv_set("x", 1)
        db.backup_to(tmp_path / "b.db")
        db.kv_set("x", 2)
        db.restore_from(tmp_path / "b.db")
        assert db.kv_get("x") == 1

    def test_newer_schema_is_refused(self, tmp_path):
        db = Database(tmp_path / "a.db")
        db.execute("PRAGMA user_version=999")
        db.close()
        with pytest.raises(RuntimeError, match="newer"):
            Database(tmp_path / "a.db")


class TestEventsAndAudit:
    async def test_slow_reader_never_blocks(self, core):
        sub = core.bus.subscribe("x", maxsize=3)
        for i in range(10):
            core.bus.publish("x", i=i)
        got = [(await sub.get()).data["i"] for _ in range(3)]
        assert got == [7, 8, 9] and sub.dropped == 7

    async def test_replay_after_reconnect(self, core):
        core.bus.publish("a")
        seq = core.bus.last_seq
        core.bus.publish("b")
        core.bus.publish("run.delta")  # live only
        assert [e.type for e in core.bus.since(seq)] == ["b"]

    def test_audit_redacts_and_detects_edits(self, core):
        core.audit.log("tool", "x", target="key gsk_" + "b" * 40)
        core.audit.log("tool", "y", note="AKIAABCDEFGHIJKLMNOP")
        rows = core.audit.search()
        assert "gsk_" not in json.dumps(rows) and "AKIA" not in json.dumps(rows)
        assert core.audit.verify()["ok"]
        core.db.execute("DELETE FROM audit WHERE id=1")
        assert not core.audit.verify()["ok"]

    def test_very_long_details_can_still_be_read(self, core):
        for detail in ({"text": 'say "hello" ' * 3000, "count": 7}, {"list": ["x" * 90] * 400}, {"deep": {"a": ["y\\" * 5000, True]}}):
            core.audit.log("tool", "long", **detail)
            row = core.audit.search(limit=1)[0]
            assert row["detail"] and len(json.dumps(row["detail"])) < 9000
        assert core.audit.search(limit=3)[2]["detail"]["count"] == 7

    def test_pruning_keeps_the_chain_valid(self, core):
        for _ in range(3):
            core.audit.log("tool", "old")
        core.db.execute("UPDATE audit SET ts=ts")  # untouched rows
        core.audit.log("tool", "new")
        assert core.audit.prune(0) == 0 and core.audit.verify()["checked"] == 4


class TestProcesses:
    async def test_output_and_exit_code(self):
        seen = []
        result = await ProcessRunner().run([PY, "-c", "print('hi'); raise SystemExit(3)"], on_output=seen.append)
        assert result.exit_code == 3 and "hi" in result.output and "".join(seen).strip() == "hi"

    async def test_timeout_kills_the_whole_tree(self):
        code = "import subprocess,sys,time; p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); print(p.pid, flush=True); time.sleep(60)"
        runner = ProcessRunner()
        result = await runner.run([PY, "-c", code], timeout=2)
        assert result.timed_out and not runner.live
        assert not psutil.pid_exists(int(result.output.strip()))

    async def test_cancellation_kills_the_child(self):
        runner = ProcessRunner()
        task = asyncio.create_task(runner.run([PY, "-c", "import time; time.sleep(60)"]))
        while not runner.live:
            await asyncio.sleep(0.02)
        pid = runner.live[0]
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not psutil.pid_exists(pid) and not runner.live

    async def test_long_output_keeps_head_and_tail(self):
        result = await ProcessRunner().run([PY, "-c", "print('START'); print('x'*200000); print('END')"], limit=5000)
        assert result.truncated and result.output.startswith("START") and "END" in result.output and len(result.output) < 6000

    def test_environment_has_no_credentials(self, monkeypatch):
        monkeypatch.setenv("MY_API_KEY", "x")
        monkeypatch.setenv("GH_TOKEN", "y")
        env = clean_env()
        assert "MY_API_KEY" not in env and "GH_TOKEN" not in env and "PATH" in env
        assert clean_env(keep=["GH_TOKEN"])["GH_TOKEN"] == "y"
