"""The permission engine: levels, approvals, grants, revocation, emergency stop."""

import asyncio
import re
from pathlib import Path

import pytest

import jarvis
from jarvis.security.levels import EGRESS, EXEC, INPUT, WRITE, Assessment, Level
from jarvis.security.permissions import _COVERS, Requester, covers, digest_of

AGENT = Requester(actor="agent:main", run_id="run_1")


def a(level, **kw):
    return Assessment(level=level, summary="do it", target="thing", **kw)


def decide(core, tool, assessment, who=AGENT, digest="d"):
    return core.permissions.decide(tool, assessment, who, digest)


async def answer(core, approve, **kw):
    for _ in range(200):
        if pending := core.permissions.pending():
            return core.permissions.resolve(pending[0]["id"], approve, **kw)
        await asyncio.sleep(0.005)
    raise AssertionError("no approval was requested")


class TestLevels:
    @pytest.mark.parametrize(("level", "action"), [(Level.READ, "allow"), (Level.NORMAL, "allow"), (Level.ELEVATED, "ask"), (Level.CRITICAL, "ask")])
    def test_defaults(self, core, level, action):
        assert decide(core, "t", a(level)).action == action

    def test_critical_cannot_be_overridden_to_allow(self, core):
        core.settings.update({"permissions": {"overrides": {"t": "allow"}}})
        assert decide(core, "t", a(Level.ELEVATED)).action == "allow"
        assert decide(core, "t", a(Level.CRITICAL)).action == "ask"

    def test_override_can_tighten(self, core):
        core.settings.update({"permissions": {"overrides": {"t": "deny"}}})
        assert decide(core, "t", a(Level.READ)).action == "deny"

    def test_hard_denial_beats_everything(self, core):
        core.settings.update({"permissions": {"overrides": {"t": "allow"}}})
        assert decide(core, "t", a(Level.NORMAL, deny="never")).action == "deny"
        assert decide(core, "t", a(Level.NORMAL, deny="never"), Requester("owner", "ui")).action == "deny"

    def test_owner_press_skips_elevated_but_not_critical(self, core):
        owner = Requester("owner", "ui")
        assert decide(core, "t", a(Level.ELEVATED), owner).action == "allow"
        assert decide(core, "t", a(Level.CRITICAL), owner).action == "ask"

    def test_lockdown_is_read_only(self, core):
        core.settings.update({"permissions": {"lockdown": True}})
        assert decide(core, "t", a(Level.READ)).action == "allow"
        assert decide(core, "t", a(Level.NORMAL), Requester("owner", "ui")).action == "deny"

    def test_voice_follows_the_same_rules(self, core):
        voice = Requester("agent:main", "voice", "run_1")
        for level in Level:
            assert decide(core, "t", a(level), voice).action == decide(core, "t", a(level)).action


class TestUntrustedContent:
    def test_new_address_needs_approval_after_reading_outside_content(self, core):
        clean = Requester("agent:x", run_id="r")
        dirty = Requester("agent:x", run_id="r", tainted=True, known_origins=frozenset({"https://ok.example"}))
        fetch = a(Level.READ, effects=frozenset({EGRESS}), origin="https://evil.example")
        assert decide(core, "web_read", fetch, clean).action == "allow"
        assert decide(core, "web_read", fetch, dirty).action == "ask"
        assert decide(core, "web_read", a(Level.READ, effects=frozenset({EGRESS}), origin="https://ok.example"), dirty).action == "allow"

    @pytest.mark.parametrize("effect", [INPUT, EXEC, WRITE])
    def test_acting_on_the_computer_needs_approval(self, core, effect):
        dirty = Requester("agent:x", run_id="r", tainted=True)
        assert decide(core, "t", a(Level.NORMAL, effects=frozenset({effect})), dirty).action == "ask"
        assert decide(core, "t", a(Level.READ), dirty).action == "allow"


class TestApprovals:
    async def test_approve_deny_and_history(self, core):
        for approve in (True, False):
            task = asyncio.create_task(core.permissions.request("t", "c", a(Level.ELEVATED), AGENT, "why", "d"))
            await answer(core, approve)
            assert (await task)[0] is approve
        assert [r["status"] for r in core.db.query("SELECT status FROM approvals ORDER BY requested_at")] == ["approved", "denied"]
        assert core.audit.search(kind="permission", status="denied")

    async def test_critical_needs_the_typed_phrase(self, core):
        task = asyncio.create_task(core.permissions.request("t", "c", a(Level.CRITICAL, confirm_phrase="delete notes.txt"), AGENT, "why", "d"))
        with pytest.raises(PermissionError, match="delete notes"):
            await answer(core, True, confirm="yes")
        await answer(core, True, confirm="Delete notes.txt")
        assert (await task)[0]

    async def test_expiry_means_no(self, core):
        core.settings.update({"permissions": {"approval_timeout_s": 5}})
        core.settings.current.permissions.__dict__["approval_timeout_s"] = 0.05
        approved, approval = await core.permissions.request("t", "c", a(Level.ELEVATED), AGENT, "why", "d")
        assert not approved and approval.status == "expired"

    async def test_grant_covers_only_its_key_and_can_be_revoked(self, core):
        task = asyncio.create_task(core.permissions.request("t", "c", a(Level.ELEVATED, grant_key="folder:a"), AGENT, "why", "d"))
        await answer(core, True, scope="run")
        await task
        assert decide(core, "t", a(Level.ELEVATED, grant_key="folder:a")).action == "allow"
        assert decide(core, "t", a(Level.ELEVATED, grant_key="folder:b")).action == "ask"
        assert decide(core, "t", a(Level.ELEVATED, grant_key="folder:a"), Requester("agent:x", run_id="other")).action == "ask"
        assert decide(core, "t", a(Level.CRITICAL, grant_key="folder:a")).action == "ask"
        assert decide(core, "t", a(Level.NORMAL, grant_key="folder:a", ask="'Delete' may not be reversible")).action == "ask"  # it was not given for that
        core.permissions.revoke_all()
        assert decide(core, "t", a(Level.ELEVATED, grant_key="folder:a")).action == "ask"

    async def test_the_card_shows_hidden_characters(self, core):
        """Text that is turned around would let a command look like another one."""
        odd = Assessment(Level.ELEVATED, "Run \u202egpj.exe", "C:/x\u200b.txt", detail={"command": ["dir \u2066& del x"]})
        task = asyncio.create_task(core.permissions.request("t", "c", odd, AGENT, "why", "d"))
        await asyncio.sleep(0.01)
        shown = core.permissions.pending()[0]
        assert shown["summary"] == "Run [U+202E]gpj.exe" and shown["target"] == "C:/x[U+200B].txt" and shown["detail"] == {"command": ["dir [U+2066]& del x"]}
        await answer(core, False)
        assert not (await task)[0]

    def test_every_lasting_permission_is_put_in_words(self):
        """The card says what "Allow for this task" covers. Each kind of key needs words of its own."""
        root = Path(jarvis.__file__).parent
        source = "".join(p.read_text(encoding="utf-8") for p in (*(root / "tools").glob("*.py"), root / "providers" / "router.py"))
        kinds = (set(re.findall(r'f"([a-z]+):\{[^"]*"', source)) - {"ui", "provider"}) | set(re.findall(r'"(media|search|scroll|finding)"', source))
        assert {"cmd", "write", "click", "mouse", "type", "keys", "web", "app", "open", "browser", "apply", "share"} <= kinds
        assert not [k for k in kinds if k not in _COVERS]
        assert covers("click:outlook|'Send' may not be reversible") == "clicking in outlook ('Send' may not be reversible)"

    async def test_approval_cannot_be_reused(self, core):
        task = asyncio.create_task(core.permissions.request("t", "c", a(Level.ELEVATED), AGENT, "why", "d"))
        done = await answer(core, True)
        await task
        with pytest.raises(KeyError):
            core.permissions.resolve(done["id"], True)

    def test_preapproved_step_must_match_exactly(self, core):
        digest = digest_of("t", {"path": "a"})
        who = Requester("workflow:w", "automation", "r", preapproved=frozenset({digest}))
        assert decide(core, "t", a(Level.ELEVATED), who, digest).action == "allow"
        assert decide(core, "t", a(Level.ELEVATED), who, digest_of("t", {"path": "b"})).action == "ask"
        assert decide(core, "t", a(Level.CRITICAL), who, digest).action == "ask"


class TestEmergencyStop:
    async def test_stop_denies_waiting_requests_and_new_actions(self, core):
        task = asyncio.create_task(core.permissions.request("t", "c", a(Level.ELEVATED), AGENT, "why", "d"))
        await asyncio.sleep(0.02)
        core.estop.trigger("test")
        assert (await task)[0] is False
        assert decide(core, "t", a(Level.NORMAL)).action == "deny"
        assert decide(core, "t", a(Level.READ)).action == "allow"
        core.estop.reset()
        assert decide(core, "t", a(Level.NORMAL)).action == "allow"

    async def test_nothing_can_be_approved_while_stopped(self, core):
        task = asyncio.create_task(core.permissions.request("t", "c", a(Level.ELEVATED), AGENT, "why", "d"))
        await asyncio.sleep(0.02)
        request_id = core.permissions.pending()[0]["id"]
        core.estop._flag.set()
        with pytest.raises(PermissionError):
            core.permissions.resolve(request_id, True)
        core.permissions.cancel_pending()
        await task
