"""The voice assistant: microphone -> words -> the same orchestrator as typed text -> spoken answer.

Voice has no rights of its own. A spoken request goes through the same agents, tools and approvals as a
typed one, and a spoken "yes" never approves anything.
"""

from __future__ import annotations

import asyncio
import io
import itertools
import logging
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from ..agents import phrases
from ..agents.intent import detect_language
from ..config.settings import ModelConfig
from ..core.extras import how_to_add
from ..providers.types import ProviderError
from .audio import AudioError, HostAudio
from .hotkeys import Hotkeys
from .listen import (
    BLOCK,
    RATE,
    Audio,
    LocalStt,
    Preroll,
    SpeechDetector,
    Transcript,
    Utterance,
    WakeWord,
    strip_wake,
)
from .models import SpeechModels, has
from .repair import is_command, understood
from .speak import Engine, VoiceInfo, choose, engines, language_of, speakable, split_sentences

if TYPE_CHECKING:
    from ..core.events import Event
    from ..runtime import Jarvis

log = logging.getLogger("jarvis.voice")


class VoiceProblem(Exception):
    """Voice cannot do this right now. The message says what is missing."""


class BrowserLink:
    """A control panel that lends its microphone and speaker, for computers where the host has none."""

    def __init__(self, send: Callable[[dict[str, Any], bytes | None], None]) -> None:
        self.send = send
        self._ids = itertools.count(1)
        self._waiting: dict[int, asyncio.Future[bool]] = {}

    async def play(self, sound: Audio, rate: int) -> bool:
        number = next(self._ids)
        done: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._waiting[number] = done
        self.send({"type": "play", "id": number, "rate": rate}, sound.tobytes())
        try:
            async with asyncio.timeout(len(sound) / rate + 5):
                return await done
        except TimeoutError:
            return True
        finally:
            self._waiting.pop(number, None)

    def played(self, number: int) -> None:
        if (done := self._waiting.get(number)) and not done.done():
            done.set_result(True)

    def silence(self) -> None:
        self.send({"type": "flush"}, None)
        for done in self._waiting.values():
            if not done.done():
                done.set_result(False)


@dataclass
class _Reply:
    language: str
    source: str
    unsaid: str = ""
    said: bool = False
    ended_at: float = 0.0  # when the owner stopped speaking, to measure how long the answer took


@dataclass
class _Line:
    text: str
    language: str
    epoch: int
    since: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)


class VoiceService:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self.models = SpeechModels(app)
        self.host = HostAudio()
        self.hotkeys = Hotkeys()
        self.link: BrowserLink | None = None
        self.engines: dict[str, Engine] = engines(self.models)
        self.muted = False
        self.problem = ""
        self._blocks: asyncio.Queue[Audio] = asyncio.Queue(400)
        self._wake: WakeWord | None = None
        self._ear = SpeechDetector(None)
        self._stt: LocalStt | None = None
        self._stt_key: tuple[str, str] = ("", "")
        self._stt_lock = asyncio.Lock()
        self._setup = asyncio.Lock()
        self._stt_ms = 5000.0  # until measured, assume it is too slow for live drafts
        self._utterance: Utterance | None = None
        self._held = False  # the talk key or button is being held down
        self._pressed_at = 0.0
        self._must_address = False  # the name has to be in the transcript
        self._woken = False  # the wake word was heard for certain
        self._preroll = Preroll(1.2)
        self._guess: tuple[int, asyncio.Task[Transcript]] | None = None
        self._draft: asyncio.Task | None = None
        self._run_up = 0
        self._transcribing = 0
        self._replies: dict[str, _Reply] = {}
        self._lines: asyncio.Queue[_Line] = asyncio.Queue()
        self._epoch = 0
        self._busy = 0  # lines waiting or being spoken
        self._silent = asyncio.Event()
        self._silent.set()
        self._ticks = 0
        self._tasks: list[asyncio.Task] = []
        self._shown: dict[str, Any] = {}
        self._devices: dict[str, Any] | None = None
        self._asked: dict[str, float] = {}  # run -> when the owner stopped speaking

    # -- state --------------------------------------------------------------------------------
    @property
    def config(self) -> Any:
        return self._app.settings.current.voice

    @property
    def state(self) -> str:
        if self._utterance:
            return "listening"
        if self._busy:
            return "speaking"
        if self._transcribing:
            return "transcribing"
        if self._replies:
            return "thinking"
        if self.config.mode == "off" or self.muted:
            return "off"
        return "idle"

    def where(self) -> str:
        """Which side has the microphone and speaker: 'host' or 'browser'."""
        if self.config.audio != "auto":
            return self.config.audio
        if self._devices is None:
            self._devices = self.host.devices()
        return "host" if self._devices["inputs"] else "browser"

    @property
    def microphone(self) -> bool:
        """Is sound being captured right now? The control panel shows exactly this."""
        return self.host.is_open or (self.link is not None and self.where() == "browser" and self._wants_sound())

    def status(self) -> dict[str, Any]:
        c = self.config
        return {
            "state": self.state, "mode": c.mode, "muted": self.muted, "microphone": self.microphone, "audio": self.where(), "browser_connected": self.link is not None,
            "problem": self.problem, "wake_phrases": c.wake_phrases if c.wake_engine == "transcript" else [self.wake_phrase()], "hotkeys": self.hotkeys.active, "hotkey_problems": self.hotkeys.problems,
        }  # fmt: skip

    def wake_phrase(self) -> str:
        return next((m["phrase"] for m in self.models.status()["wake"]["models"] if m["id"] == self.config.wake_model), self.config.wake_model)

    def _show(self, **extra: Any) -> None:
        now = self.status()
        if now != self._shown or extra:
            self._shown = now
            self._app.bus.publish("voice.state", **now, **extra)

    def _fail(self, message: str) -> None:
        self.problem = message
        self._app.bus.publish("voice.error", message=message)
        self._show()

    # -- life ---------------------------------------------------------------------------------
    async def start(self) -> None:
        spawn = self._app.spawn
        self._tasks = [spawn(self._hear(), "voice input"), spawn(self._talk(), "voice output"), spawn(self._follow(), "voice replies")]
        self._app.settings.on_change(self._changed)
        self._bind_keys()
        self._app.spawn(self.refresh(), "voice setup")

    async def stop(self) -> None:
        self.hotkeys.stop()
        self._epoch += 1
        self.host.close()

    def _changed(self, _settings: Any, changed: set[str]) -> None:
        """Settings can be changed from any thread."""
        loop = self._app.loop
        if loop and loop.is_running():
            if "desktop" in changed:
                loop.call_soon_threadsafe(self._bind_keys)
            if "voice" in changed:
                loop.call_soon_threadsafe(lambda: self._app.spawn(self.refresh(), "voice setup"))

    async def models_changed(self) -> None:
        self._stt, self._stt_key, self.engines = None, ("", ""), engines(self.models)
        await self.refresh()

    def _bind_keys(self) -> None:
        loop, desktop = self._app.loop, self._app.settings.current.desktop

        def on_loop(call: Callable[..., Any], *args: Any) -> Callable[[], None]:
            def post() -> None:
                if not loop.is_closed():
                    loop.call_soon_threadsafe(call, *args)

            return post

        actions: dict[str, Any] = {}
        if desktop.stop_hotkey:
            actions["stop"] = (desktop.stop_hotkey, lambda: self._app.estop.trigger("the stop key"), None)
        if desktop.talk_hotkey:
            actions["talk"] = (desktop.talk_hotkey, on_loop(self.talk, True), on_loop(self.talk, False))
        self.hotkeys.start(actions)

    async def refresh(self) -> None:
        """Apply the settings: open or close the microphone and load what the chosen mode needs."""
        async with self._setup:  # settings can change again while this runs
            c, self.problem = self.config, ""
            self._devices = await asyncio.to_thread(self.host.devices)
            try:
                self._wake = None
                if c.mode == "wake_word" and c.wake_engine == "openwakeword":
                    if not has("onnxruntime"):
                        raise VoiceProblem(f"The packages for the wake word are not installed. {how_to_add('voice')}")
                    path = self.models.wake_file(c.wake_model)
                    if path is None:
                        raise VoiceProblem("The wake word model is not downloaded yet. Download it in Settings > Voice, or use the talk button.")
                    self._wake = await asyncio.to_thread(WakeWord, path)
                vad = self.models.vad_file()
                self._ear = await asyncio.to_thread(SpeechDetector, vad if has("onnxruntime") else None)
                self._microphone()
            except (VoiceProblem, AudioError) as exc:
                self._fail(str(exc))
            self._show()

    def _wants_sound(self) -> bool:
        return not self.muted and (self._utterance is not None or self.config.mode in ("wake_word", "continuous"))

    def _microphone(self) -> None:
        """Open only while it is needed: with push-to-talk it is closed between requests."""
        wanted = self._wants_sound()
        if self.where() == "host":
            if wanted and not self.host.is_open:
                loop = self._app.loop
                assert loop is not None
                def heard(block: object) -> None:
                    if not loop.is_closed():
                        loop.call_soon_threadsafe(self.push, block)  # type: ignore[arg-type]

                self.host.open(self.config.input_device, heard)
            elif not wanted and self.host.is_open:
                self.host.close()
        else:
            self.host.close()
            if self.link:
                self.link.send({"type": "capture", "on": wanted}, None)

    def attach(self, link: BrowserLink | None) -> None:
        if self.link and link is not self.link:
            self.link.silence()
        self.link = link
        if link and self.where() == "browser":
            link.send({"type": "capture", "on": self._wants_sound()}, None)
        self._show()

    def detach(self, link: BrowserLink) -> None:
        if self.link is link:
            self.link = None
            self._show()

    # -- controls -----------------------------------------------------------------------------
    def set_muted(self, muted: bool) -> None:
        self.muted = muted
        if muted:
            self._utterance = None
        self._try_microphone()
        self._show()

    def _try_microphone(self) -> bool:
        try:
            self._microphone()
            return True
        except AudioError as exc:
            self._utterance = None
            self._fail(str(exc))
            return False

    def talk(self, down: bool) -> None:
        """The talk key or button. Hold it while speaking, or tap it once and just stop speaking when done."""
        if down:
            if self._utterance:  # a second tap ends the request
                self._finish_utterance()
                return
            self.quiet()
            self.muted = False
            self.problem = ""
            if self.where() == "browser" and self.link is None:
                self._fail("No microphone was found on this computer. Open the control panel and allow its microphone, or plug one in.")
                return
            self._held, self._pressed_at = True, time.monotonic()
            self._begin(wait_s=8)
        elif self._held:
            self._held = False
            if self._utterance and time.monotonic() - self._pressed_at > 0.5:
                self._finish_utterance()

    def _begin(self, *, preroll: list[Audio] | None = None, wait_s: float = 6.0, must_address: bool = False, woken: bool = False) -> None:
        c = self.config
        # Right after the wake word its last syllable is still in the air: that is not yet the request.
        self._utterance = Utterance(c.vad_threshold, c.silence_ms, c.max_utterance_s, preroll, wait_s, least=3 if woken or must_address else 2)
        self._must_address, self._woken, self._guess = must_address, woken, None
        if self._try_microphone():
            self._show()

    def cancel_listening(self) -> None:
        self._utterance, self._held = None, False
        self._try_microphone()
        self._show()

    def quiet(self, keep: str = "") -> None:
        """Stop speaking now and forget what was still to be said. Only the answer to request `keep` may follow."""
        self._epoch += 1
        self._replies = {run: reply for run, reply in self._replies.items() if run == keep}
        while not self._lines.empty():
            self._lines.get_nowait()
            self._busy -= 1
        if self.link:
            self.link.silence()
        self._app.bus.publish("voice.hush")
        self._show()

    # -- hearing ------------------------------------------------------------------------------
    def push(self, block: Audio) -> None:
        """One block of 80 ms from any source."""
        if self._wants_sound() and not self._blocks.full():
            self._blocks.put_nowait(block)

    async def _hear(self) -> None:
        while True:
            block = await self._blocks.get()
            if len(block) != BLOCK:
                continue
            try:
                await self._on_block(block)
            except (AudioError, VoiceProblem) as exc:
                self._utterance = None
                self._fail(str(exc))
            except Exception:
                log.exception("voice input failed")
                self._utterance = None
                self._fail("Voice input failed. Details are in the log.")

    async def _on_block(self, block: Audio) -> None:
        speech = self._ear.feed(block)
        self._ticks += 1
        if self._ticks % 2 == 0:
            loud = float(np.sqrt(np.mean(np.square(block.astype(np.float32)))))
            self._app.bus.publish("voice.level", level=round(min(1.0, max(0.0, (20 * np.log10(max(loud, 1)) - 30) / 45)), 3), speech=round(speech, 2))
        c = self.config
        if self._utterance:
            if self._must_address and self._wake and self._wake.feed(block) >= c.wake_threshold:
                self._must_address, self._woken = False, True
                self._app.bus.publish("voice.wake", phrase=self.wake_phrase())
            self._collect(self._utterance, block, speech)
            return
        self._preroll.append(block)
        echo_free = self.where() == "browser"  # the browser removes our own voice from the microphone
        if c.mode == "wake_word" and self._wake:
            score = self._wake.feed(block)
            if score >= c.wake_threshold and (not self._busy or c.barge_in):
                self._app.bus.publish("voice.wake", phrase=self.wake_phrase())
                self.quiet()
                self._begin(preroll=list(self._preroll), woken=True)
            elif score >= c.wake_threshold * 0.6 and not self._busy:
                self._begin(preroll=list(self._preroll), must_address=True)  # maybe: the transcript decides
            return
        if c.mode not in ("wake_word", "continuous") or (self._busy and not (echo_free and c.barge_in)):
            self._run_up = 0  # do not listen to our own voice
            return
        self._run_up = self._run_up + 1 if speech >= c.vad_threshold else 0
        if self._run_up >= (4 if self._busy else 2):
            self._run_up = 0
            if self._busy:
                self.quiet()
            self._begin(preroll=list(self._preroll)[-5:], must_address=c.mode == "wake_word")
            assert self._utterance is not None
            self._utterance.spoken = 2

    def _collect(self, utterance: Utterance, block: Audio, speech: float) -> None:
        state = utterance.add(block, speech)
        if self._held and utterance.count < utterance.limit:
            state = ""  # while the key is held, the key decides when it is over
        if state == "nothing":
            self._utterance = None
            self._app.bus.publish("voice.nothing", reason="silence")
            self._try_microphone()
            self._show()
        elif state == "end":
            self._finish_utterance()
        elif utterance.enough and utterance.quiet == 4 and not self._held:
            # Probably finished. Start now; if more speech follows, this result is thrown away.
            self._guess = (utterance.spoken, self._app.spawn(self._recognize(utterance.sound()), "transcription"))
        elif self.config.partials and self._stt_ms < 700 and utterance.spoken >= 6 and utterance.count % 12 == 0 and not (self._draft and not self._draft.done()):
            self._draft = self._app.spawn(self._show_draft(utterance), "draft")

    async def _show_draft(self, utterance: Utterance) -> None:
        try:
            draft = await self._recognize(utterance.sound(), draft=True)
        except (VoiceProblem, ProviderError):
            return
        if self._utterance is utterance and draft.text:
            self._app.bus.publish("voice.partial", text=draft.text)

    def _finish_utterance(self) -> None:
        utterance, self._utterance, self._held = self._utterance, None, False
        self._ear.reset()
        self._preroll.clear()
        if self._wake:
            self._wake.reset()
        self._try_microphone()
        if utterance is None:
            return
        if not utterance.enough:
            self._app.bus.publish("voice.nothing", reason="silence")
            self._show()
            return
        guess = self._guess[1] if self._guess and self._guess[0] == utterance.spoken else None
        self._app.spawn(self._handle(utterance.sound(), guess, self._must_address, self._woken, time.monotonic()), "voice request")

    async def _handle(self, sound: Audio, guess: asyncio.Task[Transcript] | None, must_address: bool, woken: bool, ended: float) -> None:
        self._transcribing += 1
        self._show()
        try:
            heard = await (guess or self._recognize(sound))
        except (VoiceProblem, ProviderError) as exc:
            self._fail(str(exc))
            return
        finally:
            self._transcribing -= 1
            self._show()
        self._app.metrics.record("voice.stt_ms", heard.ms, engine=heard.engine)
        addressed, text = strip_wake(heard.text, self.config.wake_phrases, certain=woken)
        if must_address and not addressed:
            return  # people talking to each other; nothing is stored or sent
        if not text:
            if addressed:  # only the name was said: now the request follows
                self._begin(wait_s=6)
            else:
                self._app.bus.publish("voice.nothing", reason="unclear")
            return
        meant, _intent = understood(text)
        self._app.bus.publish("voice.final", text=meant, heard=text, language=heard.language, ms=round(heard.ms), engine=heard.engine)
        self.heard(meant, ended)

    def heard(self, text: str, ended: float = 0.0) -> None:
        """Hand a spoken request to the orchestrator, in the conversation that is open on the screen."""
        run = self._app.orchestrator.submit(text, source="voice", conversation_id=self._app.orchestrator.current)
        self._asked[run.id] = ended

    # -- recognizing --------------------------------------------------------------------------
    async def _recognize(self, sound: Audio, *, draft: bool = False) -> Transcript:
        c = self.config.stt
        async with self._stt_lock:
            if c.engine == "openai":
                return await self._recognize_remote(sound)
            key = (c.model, c.device)
            if self._stt is None or self._stt_key != key:
                if not has("faster_whisper"):
                    raise VoiceProblem(f"The packages for speech recognition are not installed. {how_to_add('voice')}")
                folder = self.models.stt_folder(c.model)
                if folder is None:
                    raise VoiceProblem(f"The speech model '{c.model}' is not downloaded yet. Download it in Settings > Voice.")
                self._stt = await asyncio.to_thread(LocalStt, folder, c.device)
                self._stt_key = key
                self._app.metrics.record("model.load_ms", self._stt.load_ms, model=f"whisper {c.model}")
            heard = await asyncio.to_thread(self._stt.transcribe, sound, c.language, draft=draft, known=is_command)
            self._stt_ms = heard.ms
            return heard

    async def _recognize_remote(self, sound: Audio) -> Transcript:
        s = self._app.settings.current
        provider = s.provider(s.voice.stt.provider)
        if provider is None:
            raise VoiceProblem("Choose a provider for speech recognition in Settings > Voice.")
        adapter = self._app.router.adapter(provider)
        # The router decides what counts as local: a label in the settings is not enough.
        where = self._app.router.locality(provider, ModelConfig(id="speech", provider=provider.id, model=s.voice.stt.model))
        if where != "local" and (s.routing.local_only or s.routing.private_data_to_cloud == "deny"):
            raise VoiceProblem(f"Your settings keep private data on this computer, so your voice is not sent to {provider.name}. Choose local speech recognition in Settings > Voice.")
        if not hasattr(adapter, "transcribe"):
            raise VoiceProblem(f"{provider.name} offers no speech recognition that JARVIS can use.")
        file = io.BytesIO()
        with wave.open(file, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(sound.tobytes())
        started = time.perf_counter()
        language = None if s.voice.stt.language == "auto" else s.voice.stt.language
        answer = await adapter.transcribe(s.voice.stt.model, file.getvalue(), language)
        return Transcript(str(answer.get("text", "")).strip(), str(answer.get("language", "")), (time.perf_counter() - started) * 1000, provider.name)

    # -- answering ----------------------------------------------------------------------------
    async def _follow(self) -> None:
        """Speaks answers sentence by sentence while they are being written."""
        events = self._app.bus.subscribe("run.", "approval.requested", "voice.quiet", "estop")
        async for event in events:
            try:
                self._on_event(event)
            except Exception:
                log.exception("voice reply failed")

    def _on_event(self, event: Event) -> None:
        data = event.data
        if event.type == "voice.quiet" or (event.type == "estop" and data["active"]):
            self.quiet(data.get("keep", ""))
            return
        if event.type == "run.created":
            wanted = self.config.speak_replies
            if wanted == "always" or (wanted == "voice" and data["source"] == "voice"):
                self._replies[data["id"]] = _Reply(detect_language(data["text"]), data["source"], ended_at=self._asked.pop(data["id"], 0.0))
                self._show()
            return
        reply = self._replies.get(data.get("run_id") or "")
        if reply is None:
            return
        if event.type == "run.delta":
            reply.unsaid += data["text"]
            if "```" not in reply.unsaid:
                ready, reply.unsaid = split_sentences(reply.unsaid, final=False)
                for sentence in ready:
                    self._say(sentence, reply)
        elif event.type == "run.note":
            self._say(reply.unsaid, reply)
            reply.unsaid = ""
        elif event.type == "run.reset":
            reply.unsaid = ""
        elif event.type == "approval.requested":
            self._say(phrases.APPROVAL[reply.language], reply)  # type: ignore[index]
        elif event.type == "run.finished":
            self._replies.pop(data["run_id"], None)
            rest = reply.unsaid if reply.said and data["status"] == "done" else "" if data["status"] == "cancelled" else data["text"]
            for sentence in split_sentences(speakable(rest))[0]:
                self._say(sentence, reply)
            if reply.source == "voice":
                self._app.spawn(self._after_reply(), "follow-up")
            self._show()

    async def _after_reply(self) -> None:
        """Keep listening for a moment, so a follow-up question needs no wake word."""
        await self._silent.wait()
        c = self.config
        if c.mode == "wake_word" and c.follow_up_s > 0 and not self._utterance and not self._replies and not self.muted:
            await asyncio.sleep(0.25)  # let the room go quiet
            while not self._blocks.empty():
                self._blocks.get_nowait()
            self._ear.reset()
            self._begin(wait_s=c.follow_up_s)

    def _say(self, text: str, reply: _Reply) -> None:
        text = speakable(text)
        if text and any(ch.isalnum() for ch in text):
            since = reply.ended_at if not reply.said else 0.0
            reply.said = True
            self._enqueue(_Line(text, "hi" if language_of(text) == "hi" else reply.language if reply.language != "hi" else "en", self._epoch, since))

    def say(self, text: str, language: str = "") -> None:
        """Speak something the owner asked to hear, for example to try a voice."""
        for sentence in split_sentences(speakable(text))[0]:
            self._enqueue(_Line(sentence, language or language_of(sentence), self._epoch))

    def chime(self, times: int = 4) -> None:
        """Rings like an alarm clock. Saying 'stop', or anything else that ends speech, ends it too."""
        rate = 22_050
        parts = []
        for pitch in (880, 1175):
            t = np.arange(int(rate * 0.2)) / rate
            parts.append(np.sin(2 * np.pi * pitch * t) * np.minimum(1, np.minimum(t, t[::-1]) * 60) * 0.35)
        ring = np.concatenate([*parts, *parts, np.zeros(int(rate * 0.7))])
        sound = (np.tile(ring, times) * 32767 * self.config.tts.volume).astype(np.int16)
        self._enqueue(_Line("", "en", self._epoch, extra={"sound": sound, "rate": rate}))

    def _enqueue(self, line: _Line) -> None:
        self._busy += 1
        self._silent.clear()
        self._lines.put_nowait(line)
        self._show()

    def voices(self) -> list[VoiceInfo]:
        out: list[VoiceInfo] = []
        for engine in self.engines.values():
            try:
                out += engine.voices()
            except Exception as exc:
                log.warning("voices of %s: %s", engine.id, exc)
        return out

    def pick(self, language: str) -> tuple[Engine, VoiceInfo] | None:
        c = self.config.tts
        wanted = c.voice_hi if language == "hi" else c.voice_en
        for engine in self.engines.values():
            if c.engine in ("auto", engine.id) and (voice := choose(engine.voices(), language, wanted)):
                return engine, voice
        return None

    async def _talk(self) -> None:
        """Renders the next sentence while the current one is playing, so there is no gap."""
        ready: asyncio.Queue[tuple[_Line, tuple[Audio, int] | None]] = asyncio.Queue(2)

        async def render() -> None:
            while True:
                line = await self._lines.get()
                sound = None
                if line.epoch == self._epoch and (self.config.tts.engine != "off" or line.extra):
                    try:
                        sound = await self._render(line)
                    except (VoiceProblem, AudioError) as exc:
                        self._fail(str(exc))
                    except Exception as exc:
                        log.exception("speech output failed")
                        self._fail(f"The answer could not be spoken: {exc}")
                await ready.put((line, sound))

        self._tasks.append(self._app.spawn(render(), "speech rendering"))
        while True:
            line, sound = await ready.get()
            try:
                if sound is not None and line.epoch == self._epoch:
                    if line.since:
                        self._app.metrics.record("voice.answer_ms", (time.monotonic() - line.since) * 1000)
                    if line.text:
                        self._app.bus.publish("voice.speaking", text=line.text, language=line.language)
                    await self._play(line, *sound)
            except AudioError as exc:
                self._fail(str(exc))
            finally:
                self._busy = max(0, self._busy - 1)
                if not self._busy:
                    self._silent.set()
                self._show()

    async def _render(self, line: _Line) -> tuple[Audio, int] | None:
        if "sound" in line.extra:
            return line.extra["sound"], line.extra["rate"]
        found = await asyncio.to_thread(self.pick, line.language)
        if found is None:
            if self.config.tts.engine in ("auto", "browser") and self.link:
                self._app.bus.publish("voice.say", text=line.text, language=line.language, rate=self.config.tts.rate)
                await asyncio.sleep(min(20, 0.5 + len(line.text) * 0.065 / self.config.tts.rate))
                return None
            if line.language == "hi":
                raise VoiceProblem("No Hindi voice is installed. Add one in Windows Settings > Time & language > Speech, or download a Piper voice in Settings > Voice.")
            raise VoiceProblem("No voice is installed, so the answer is shown only as text.")
        engine, voice = found
        started = time.perf_counter()
        sound, rate = await asyncio.to_thread(engine.render, line.text, voice.id, self.config.tts.rate)
        self._app.metrics.record("voice.tts_ms", (time.perf_counter() - started) * 1000, engine=engine.id)
        if self.config.tts.volume < 1:
            sound = (sound.astype(np.float32) * self.config.tts.volume).astype(np.int16)
        return sound, rate

    async def _play(self, line: _Line, sound: Audio, rate: int) -> None:
        if not len(sound):
            return
        if self.where() == "browser" or not (self._devices or {}).get("outputs", [1]):
            if self.link:
                await self.link.play(sound, rate)
            return
        await asyncio.to_thread(self.host.play, sound, rate, self.config.output_device, lambda: line.epoch == self._epoch)
