"""Receives every request, by voice or text, and sees it through to a recorded result."""

from __future__ import annotations

import asyncio
import json
import logging
import platform
import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..core.db import dumps, new_id
from ..providers.router import AllModelsFailed
from ..providers.types import ChatRequest, Message, estimate_tokens
from ..security.permissions import Requester
from . import phrases
from .definitions import AGENTS, CORE, DELEGATES, VOICE, Agent
from .intent import Intent, Step, detect_language, parse
from .loop import BudgetExceeded, RunState, run_agent

if TYPE_CHECKING:
    from ..runtime import Jarvis

log = logging.getLogger("jarvis.runs")
HISTORY_TOKENS = 2500


class Places:
    """Limits how many requests think at the same time. A changed limit counts at once."""

    def __init__(self, limit: Callable[[], int]) -> None:
        self._limit = limit
        self._used = 0
        self._waiting: list[asyncio.Future[None]] = []

    async def __aenter__(self) -> None:
        while self._used >= self._limit():
            turn: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            self._waiting.append(turn)
            try:
                await turn
            finally:
                self._waiting.remove(turn)
        self._used += 1

    async def __aexit__(self, *_problem: object) -> None:
        self._used -= 1
        self.look_again()

    def look_again(self) -> None:
        for turn in self._waiting:
            if not turn.done():
                turn.set_result(None)


class Orchestrator:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self.runs: dict[str, RunState] = {}  # active only
        self._places = Places(lambda: app.settings.current.performance.max_concurrent_runs)
        app.settings.on_change(self._on_settings)
        self._turns: dict[str, asyncio.Lock] = {}
        self._recent: tuple[str, str, str, float] = ("", "", "", 0.0)
        self.current: str | None = None  # the conversation open on the screen; spoken requests continue it
        app.estop.on_trigger(self._on_estop)

    def _on_settings(self, _settings: object, changed: set[str]) -> None:
        if "performance" in changed and self._app.loop and self._app.loop.is_running():
            self._app.loop.call_soon_threadsafe(self._places.look_again)

    # -- entry points -------------------------------------------------------------------------
    def submit(self, text: str, *, source: str = "text", conversation_id: str | None = None, agent: str = "") -> RunState:
        """Start working on a request. Returns at once; progress arrives as events."""
        text = text.strip()
        if not text:
            raise ValueError("the request is empty")
        if len(text) > 60_000:
            raise ValueError("the request is too long; save it as a file and ask about the file")
        now = time.time()
        old_text, old_source, old_id, at = self._recent
        if text == old_text and source == old_source and now - at < 1.5 and old_id in self.runs:
            return self.runs[old_id]  # a double press or an echo, not a second request
        workflow = self._app.automation.match(text) if source != "automation" else ""
        intent = Intent("automation", [Step("workflow_run", {"workflow": workflow})], rule="workflow", language=detect_language(text)) if workflow else parse(text)
        if agent in AGENTS and AGENTS[agent].tools:
            intent = Intent(agent, language=intent.language, control=intent.control)
        conversation_id = self._conversation(conversation_id, text)
        if source != "automation":  # work in the background does not take over the open conversation
            self.current = conversation_id
        run_id = new_id("run")
        who = Requester(f"agent:{intent.agent}", source, run_id)
        run = RunState(run_id, conversation_id, text, source, intent.agent, who, intent.language, self._app.settings.current.active_project)
        run.learn_urls(text)
        self.runs[run_id] = run
        self._recent = (text, source, run_id, now)
        db = self._app.db
        db.insert("messages", {"id": new_id("msg"), "conversation_id": conversation_id, "run_id": run_id, "role": "user", "content": self._app.secrets.redact(text), "meta": dumps({"source": source}), "created_at": now})
        db.insert("runs", {
            "id": run_id, "conversation_id": conversation_id, "source": source, "text": self._app.secrets.redact(text), "agent": intent.agent, "status": "queued",
            "route": intent.rule or "model", "project_id": run.project_id, "created_at": now,
        })  # fmt: skip
        self._app.audit.log("command", text[:300], actor="owner", target=intent.rule or intent.agent, run_id=run_id, source=source, language=intent.language)
        self._app.bus.publish("run.created", id=run_id, conversation_id=conversation_id, text=text, source=source, agent=intent.agent, rule=intent.rule, created_at=now)
        run.task = self._app.spawn(self._run(run, intent), f"run {run_id}")
        run.task.add_done_callback(lambda _t: self._close_unstarted(run, now))
        return run

    def _close_unstarted(self, run: RunState, started: float) -> None:
        """A task cancelled before its first step never reaches its own cleanup, so finish the run here."""
        if self.runs.get(run.id) is run:
            run.status, run.error = "cancelled", "Stopped by the emergency stop." if self._app.estop.active else "Stopped."
            self._finish(run, started)

    def cancel(self, run_id: str) -> bool:
        run = self.runs.get(run_id)
        if run is None or run.task is None or run.status in ("done", "failed", "cancelled"):
            return False
        run.status = "cancelling"
        self._app.permissions.cancel_pending(run_id)
        run.task.cancel()
        return True

    def cancel_all(self, except_id: str = "") -> int:
        return sum(self.cancel(run_id) for run_id in list(self.runs) if run_id != except_id)

    def _on_estop(self) -> None:
        if self._app.loop and self._app.loop.is_running():
            self._app.loop.call_soon_threadsafe(self.cancel_all)

    # -- conversations ------------------------------------------------------------------------
    def _conversation(self, conversation_id: str | None, text: str) -> str:
        db, now = self._app.db, time.time()
        if conversation_id and db.one("SELECT id FROM conversations WHERE id=?", (conversation_id,)):
            db.update("conversations", conversation_id, updated_at=now)
            return conversation_id
        new = new_id("conv")
        db.insert("conversations", {"id": new, "title": self._app.secrets.redact(text)[:80], "created_at": now, "updated_at": now, "project_id": self._app.settings.current.active_project})
        self._app.bus.publish("conversation.created", id=new)
        return new

    async def forget(self, conversation_id: str) -> None:
        """Deletes what was said and what the tools returned. Which actions ran stays in the activity log."""
        app = self._app
        running = [r for r in self.runs.values() if r.conversation_id == conversation_id and r.task]
        for run in running:
            self.cancel(run.id)
        if running:
            await asyncio.wait([r.task for r in running if r.task], timeout=5)
        for memory in app.memory.list("summary", conversation_id):
            app.memory.delete(memory["id"])
        its_runs = "SELECT id FROM runs WHERE conversation_id=?"
        with app.db.tx() as conn:
            conn.execute(f"UPDATE tool_calls SET args='{{}}', result=NULL, error=NULL WHERE run_id IN ({its_runs})", (conversation_id,))
            conn.execute(f"UPDATE approvals SET detail='{{}}' WHERE run_id IN ({its_runs})", (conversation_id,))
            conn.execute("UPDATE runs SET text='(deleted)', error=NULL WHERE conversation_id=?", (conversation_id,))
            conn.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))  # its messages go with it
            conn.execute("DELETE FROM kv WHERE key=?", (f"summary:{conversation_id}",))
        self._turns.pop(conversation_id, None)
        if self.current == conversation_id:
            self.current = None
        app.audit.log("memory", "conversation deleted", actor="owner", target=conversation_id)

    def _summary_marks(self, conversation_id: str) -> dict[str, bool]:
        """What the summary was made of. It keeps the marks of the messages it replaced."""
        return {"private": False, "tainted": False, **(self._app.db.kv_get(f"summary:{conversation_id}") or {})}

    def _history(self, run: RunState) -> list[Message]:
        """Recent turns, newest last, within a small budget. Older ones are in the summary."""
        convo = self._app.db.one("SELECT * FROM conversations WHERE id=?", (run.conversation_id,)) or {}
        rows = self._app.db.query(
            "SELECT role, content, meta FROM messages WHERE conversation_id=? AND run_id!=? AND created_at>? ORDER BY created_at DESC LIMIT 24",
            (run.conversation_id, run.id, convo.get("summarized_through") or 0),
        )
        out: list[Message] = []
        used = 0
        for row in rows:
            meta = json.loads(row["meta"])
            used += estimate_tokens(row["content"])
            if used > HISTORY_TOKENS and out:
                break
            if meta.get("tainted"):
                run.who.tainted = True
            out.append(Message(row["role"], row["content"], private=meta.get("private", "")))
        out.reverse()
        if convo.get("summary"):
            marks = self._summary_marks(run.conversation_id)
            private = "earlier conversation" if marks["private"] else ""
            run.who.tainted = run.who.tainted or marks["tainted"]
            out.insert(0, Message("system", f"Summary of the conversation so far: {convo['summary']}", private=private))
        return out

    async def _messages(self, run: RunState, agent: Agent, task: str = "") -> list[Message]:
        app, s = self._app, self._app.settings.current
        parts = [CORE.format(name=s.owner.name, language=phrases.language_rule(run.language, s.owner.language)), agent.prompt]  # type: ignore[arg-type]
        if run.source == "voice":
            parts.append(VOICE)
        if s.owner.instructions:
            parts.append(f"Standing instructions from the owner:\n{s.owner.instructions}")
        where = f"Now: {time.strftime('%A %d %B %Y, %H:%M')}. Computer: {platform.system()} {platform.release()}."
        if project := app.active_project_path():
            where += f" Open project: {project.name} at {project}."
        elif folder := app.path_policy.default_dir():
            where += f" Default folder: {folder}."
        missing = [t.name for tid in agent.tools if (t := app.tools.get(tid)) and t.available and not t.available(app)[0]]
        if missing:
            where += f" Not available right now: {', '.join(missing[:8])}."
        parts.append(where)
        messages = [Message("system", "\n\n".join(p for p in parts if p))]
        memories = await app.memory.context_for(task or run.text, run.project_id)
        plain = [m for m in memories if not m["sensitive"]]
        sensitive = [m for m in memories if m["sensitive"]]
        if plain:
            messages.append(Message("system", "What you remember about the owner:\n" + "\n".join(f"- {m['content']}" for m in plain)))
        if sensitive:
            messages.append(Message("system", "Sensitive memories, use only if needed:\n" + "\n".join(f"- {m['content']}" for m in sensitive), private="sensitive memories"))
        if not task:
            messages += self._history(run)
        messages.append(Message("user", task or run.text))
        return messages

    # -- running ------------------------------------------------------------------------------
    async def _run(self, run: RunState, intent: Intent) -> None:
        app = self._app
        started = time.time()
        try:
            async with asyncio.timeout(app.settings.current.performance.run_deadline_s):
                if intent.control:
                    self._begin(run, started)
                    self._control(run, intent)
                elif intent.steps:
                    self._begin(run, started)  # everyday commands never wait behind a long task
                    await self._direct(run, intent)
                else:
                    lock = self._turns.setdefault(run.conversation_id, asyncio.Lock())
                    async with lock, self._places:
                        self._begin(run, started)
                        await self._think(run, intent)
            run.status = "done" if not run.error else "failed"
        except asyncio.CancelledError:
            run.status, run.error = "cancelled", "Stopped."
            if app.estop.active:
                run.error = "Stopped by the emergency stop."
        except TimeoutError:
            run.status, run.error = "failed", f"The task was stopped after {app.settings.current.performance.run_deadline_s / 60:.0f} minutes, which is the limit in Settings."
        except (AllModelsFailed, BudgetExceeded) as exc:
            run.status, run.error = "failed", str(exc)
        except Exception as exc:
            log.exception("run %s failed", run.id)
            run.status, run.error = "failed", f"Something went wrong inside JARVIS: {type(exc).__name__}: {exc}"
        finally:
            self._finish(run, started)

    def _begin(self, run: RunState, started: float) -> None:
        run.status = "running"
        self._app.db.update("runs", run.id, status="running", started_at=time.time(), agent=run.agent)
        self._app.metrics.record("run.route_ms", (time.time() - started) * 1000)
        self._app.bus.publish("run.started", run_id=run.id, agent=run.agent)

    def _finish(self, run: RunState, started: float) -> None:
        app, now = self._app, time.time()
        text = run.answer or run.error
        last = run.models[-1] if run.models else {}
        app.db.update(
            "runs", run.id, status=run.status, error=app.secrets.redact(run.error), agent=run.agent, provider=last.get("provider"), model=last.get("label"), steps=run.steps,
            tokens_in=run.tokens_in, tokens_out=run.tokens_out, finished_at=now,
        )  # fmt: skip
        sources = run.scratch.get("sources", [])
        meta = {"agent": run.agent, "models": run.models, "status": run.status, "tainted": run.who.tainted, "private": ", ".join(sorted(run.private)), **({"sources": sources} if sources else {})}
        if app.db.one("SELECT id FROM conversations WHERE id=?", (run.conversation_id,)):
            app.db.insert("messages", {"id": new_id("msg"), "conversation_id": run.conversation_id, "run_id": run.id, "role": "assistant", "content": app.secrets.redact(text), "meta": dumps(meta), "created_at": now})
            app.db.update("conversations", run.conversation_id, updated_at=now)
        self.runs.pop(run.id, None)
        app.metrics.record("run.total_ms", (now - started) * 1000, agent=run.agent)
        if run.status != "done":
            app.audit.log("error" if run.status == "failed" else "command", f"request {run.status}", actor=run.who.actor, run_id=run.id, status=run.status, error=run.error)
        app.bus.publish(
            "run.finished", run_id=run.id, conversation_id=run.conversation_id, status=run.status, text=text, error=run.error, agent=run.agent, models=run.models, steps=run.steps,
            tokens_in=run.tokens_in, tokens_out=run.tokens_out, duration_ms=(now - started) * 1000, source=run.source, language=run.language, sources=sources,
        )  # fmt: skip
        if run.status == "done" and run.steps and app.settings.current.memory.auto_summarize:
            app.spawn(self._summarize(run), "conversation summary")

    def _control(self, run: RunState, intent: Intent) -> None:
        app, language = self._app, intent.language
        if intent.control == "quiet":
            app.bus.publish("voice.quiet")
            run.answer = ""
        elif intent.control == "estop":
            others = self.cancel_all(run.id)
            run.task = None  # keep this run alive while everything else stops
            app.estop.trigger("the owner said emergency stop")
            run.answer = phrases.ESTOP[language]
            log.info("emergency stop, %s runs ended", others)
        else:
            app.bus.publish("voice.quiet", keep=run.id)  # the short confirmation may still be spoken
            stopped = self.cancel_all(run.id) + app.automation.cancel_all()
            active = len(app.executor.active)
            app.executor.cancel_all()
            app.processes.kill_all()
            run.answer = (phrases.STOPPED if stopped or active else phrases.NOTHING)[language]

    async def _direct(self, run: RunState, intent: Intent) -> None:
        """Commands the rules understood. Permissions apply exactly as for any other call."""
        replies, outside = [], False
        run.scratch["run"] = run
        for step in intent.steps:
            run.tool_calls += 1
            result = await self._app.executor.execute(step.tool, step.args, run.who, scratch=run.scratch)
            if result.private:
                run.private.add(result.private)
            outside = outside or bool(result.untrusted)
            if not result.ok:
                replies.append(result.summary)
                run.error = " ".join(replies)
                break
            detail = result.content if step.tool in ("system_status", "screen_look", "file_search", "terminal_run", "project_test", "process_list", "window_list", "network_info", "weather", "internet_speed", "clipboard", "code_scan", "events_check") else ""
            reply = phrases.reply_for(step.tool, step.args, result.data, result.summary, intent.language)
            replies.append(detail if detail and run.source != "voice" else reply if step.tool != "screen_look" else result.content)
        else:
            run.answer = " ".join(replies) if len(replies) < 3 else "\n".join(replies)
        run.who.tainted = run.who.tainted or outside  # the steps were the owner's words, but a later request reads what they returned

    async def _think(self, run: RunState, intent: Intent) -> None:
        if not intent.confident:
            run.agent = await self._route_with_model(run, intent.agent)
            run.who.actor = f"agent:{run.agent}"
            self._app.bus.publish("run.agent", run_id=run.id, agent=run.agent)
        agent = AGENTS[run.agent]
        messages = await self._messages(run, agent)
        run.answer = await run_agent(self._app, agent, messages, run) or "Done."

    async def _route_with_model(self, run: RunState, fallback: str) -> str:
        """Ask a small model which agent fits. Any problem falls back to the rules' choice."""
        app = self._app
        setting = app.settings.current.routing.llm_router
        if setting == "never" or not app.router.chain("router"):
            return fallback
        options = "\n".join(f"{a}: {AGENTS[a].description}" for a in ("main", *DELEGATES))
        ask = f"Pick the one agent that fits the request best. Reply with its name only.\n{options}\n\nRequest: {run.text[:600]}"
        try:
            async with asyncio.timeout(8):
                text, _ = await app.router.complete(ChatRequest([Message("user", ask)], max_output=60, temperature=0, think=False), "router", run.who, run.scratch)
        except (AllModelsFailed, TimeoutError):
            return fallback
        found = re.search(r"\b(" + "|".join(("main", *DELEGATES)) + r")\b", text.lower())
        return found[1] if found else fallback

    async def delegate(self, run: RunState, agent_id: str, task: str, depth: int) -> str:
        """A specialist works on part of a run, inside the same limits, permissions and history."""
        app = self._app
        if depth >= app.settings.current.performance.max_delegation_depth:
            return "Not delegated: the limit for agents calling agents is reached. Do this part yourself."
        agent = AGENTS[agent_id]
        app.bus.publish("run.delegated", run_id=run.id, agent=agent_id, task=task)
        app.audit.log("command", f"delegated to {agent.name}", actor=run.who.actor, target=task[:300], run_id=run.id)
        messages = await self._messages(run, agent, task)
        previous = run.who.actor
        run.who.actor = f"agent:{agent_id}"
        try:
            return await run_agent(app, agent, messages, run, depth=depth + 1)
        finally:
            run.who.actor = previous
            app.bus.publish("run.returned", run_id=run.id, agent=agent_id)

    async def _summarize(self, run: RunState) -> None:
        """Condense older turns once a conversation gets long, so context stays small."""
        app = self._app
        convo = app.db.one("SELECT * FROM conversations WHERE id=?", (run.conversation_id,))
        if not convo:
            return
        rows = app.db.query("SELECT role, content, meta, created_at FROM messages WHERE conversation_id=? AND created_at>? ORDER BY created_at", (run.conversation_id, convo["summarized_through"]))
        if sum(estimate_tokens(r["content"]) for r in rows) < HISTORY_TOKENS * 1.6 or len(rows) < 8:
            return
        old = rows[:-6]
        marks = {k: v or any(json.loads(r["meta"]).get(k) for r in old) for k, v in self._summary_marks(run.conversation_id).items()}
        private = marks["private"]
        text = "\n".join(f"{r['role']}: {r['content'][:1500]}" for r in old)
        prompt = f"Summarize this conversation in at most 150 words. Keep decisions, names, file paths and open tasks. Earlier summary: {convo['summary'] or 'none'}\n\n{text}"
        # Background work never interrupts the owner with an approval, so private text stays on local models.
        memory = {"local_only": private}
        try:
            summary, _ = await app.router.complete(ChatRequest([Message("user", prompt, private="earlier conversation" if private else "")], max_output=400), "chat", Requester("agent:memory", "automation"), memory)
        except AllModelsFailed:
            return
        if summary:
            app.db.update("conversations", run.conversation_id, summary=summary, summarized_through=old[-1]["created_at"])
            app.db.kv_set(f"summary:{run.conversation_id}", marks)
            for memory_row in app.memory.list("summary", run.conversation_id):
                app.memory.delete(memory_row["id"])
            app.memory.add("summary", summary, title=convo["title"], scope=run.conversation_id, source="agent:memory", sensitive=private)
