"""The voice pipeline with a simulated microphone and speaker. Real models are used in the last class."""

import asyncio
import os
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from jarvis.voice.hotkeys import parse as parse_hotkey
from jarvis.voice.listen import BLOCK, SpeechDetector, Transcript, Utterance, strip_wake
from jarvis.voice.service import BrowserLink
from jarvis.voice.speak import VoiceInfo, choose, speakable, split_sentences

LOUD = (np.sin(np.arange(BLOCK) / 5) * 9000).astype(np.int16)
QUIET = np.random.default_rng(1).normal(0, 20, BLOCK).astype(np.int16)


class FakeHost:
    def __init__(self):
        self.is_open, self.played, self.slow, self.opened = False, [], 0.0, 0

    def devices(self): return {"inputs": ["Mic"], "outputs": ["Speaker"], "error": ""}
    def open(self, device, deliver): self.is_open, self.opened = True, self.opened + 1
    def close(self): self.is_open = False

    def play(self, sound, rate, device="", wanted=lambda: True):
        end = time.monotonic() + self.slow
        while time.monotonic() < end:
            if not wanted():
                self.played.append(("cut", len(sound)))
                return False
            time.sleep(0.005)
        self.played.append(("done", len(sound)))
        return True


class FakeStt:
    def __init__(self): self.heard, self.calls, self.delay = [], 0, 0.0

    def transcribe(self, sound, language="auto", *, draft=False, known=None):
        self.calls += 1
        time.sleep(self.delay)
        return Transcript(self.heard[0] if len(self.heard) == 1 else self.heard.pop(0), "en", 5, "fake")


class FakeTts:
    id = "sapi"
    def __init__(self): self.said = []
    def voices(self): return [VoiceInfo("gb", "British", "en-GB", "sapi"), VoiceInfo("in", "Indian", "en-IN", "sapi"), VoiceInfo("hi", "Hindi", "hi-IN", "sapi")]

    def render(self, text, voice, rate):
        self.said.append((voice, text))
        return np.ones(100, np.int16), 16000


@pytest.fixture
async def voice(app, monkeypatch):
    v = app.voice
    v.host, v.tts, v.fake_stt = FakeHost(), FakeTts(), FakeStt()
    v.engines = {"sapi": v.tts}
    monkeypatch.setattr("jarvis.voice.service.LocalStt", lambda *a: v.fake_stt)
    v.fake_stt.load_ms = 1
    folder = app.paths.models / "speech" / "stt" / "small"
    folder.mkdir(parents=True)
    (folder / "model.bin").touch()
    (folder / "config.json").touch()
    monkeypatch.setattr("jarvis.voice.service.has", lambda name: True)
    await v.refresh()
    yield v


async def speak(voice, blocks=8, silence=14):
    """The owner says something and then falls silent."""
    for _ in range(blocks):
        voice.push(LOUD)
    for _ in range(silence):
        voice.push(QUIET)
    await settle(voice)


async def settle(voice, seconds=3):
    end = time.monotonic() + seconds
    calm = 0
    while time.monotonic() < end and calm < 6:
        await asyncio.sleep(0.01)
        calm = calm + 1 if voice._blocks.empty() and not voice._replies and not voice._busy and not voice._transcribing else 0


class TestTalking:
    async def test_tap_speak_and_hear_the_answer(self, app, voice, fleet):
        fleet.scripts["g1"] = [{"text": "Paris is the capital of France. It lies on the Seine."}]
        voice.fake_stt.heard = ["What is the capital of France?"]
        voice.talk(True)
        voice.talk(False)
        assert voice.state == "listening" and voice.host.is_open
        await speak(voice)
        assert [t for _, t in voice.tts.said] == ["Paris is the capital of France.", "It lies on the Seine."]
        assert not voice.host.is_open  # with push-to-talk the microphone is closed again
        run = app.db.one("SELECT source, text FROM runs")
        assert run == {"source": "voice", "text": "What is the capital of France?"}
        assert "at most three short sentences" in str(fleet.requests[-1]["body"])

    async def test_holding_the_key_ignores_pauses(self, app, voice, fleet):
        voice.fake_stt.heard = ["volume 20"]
        voice.talk(True)
        await speak(voice, 5, 20)
        assert voice.state == "listening"
        voice._pressed_at -= 1
        voice.talk(False)
        await settle(voice)
        assert app.db.one("SELECT text FROM runs")["text"] == "volume 20"

    async def test_silence_and_noise_do_nothing(self, app, voice):
        voice.fake_stt.heard = [""]
        voice.talk(True)
        voice.talk(False)
        for _ in range(110):
            voice.push(QUIET)
        await settle(voice)
        assert voice.state == "idle" and voice.fake_stt.calls == 0 and not app.db.one("SELECT * FROM runs")
        voice.talk(True)
        voice.talk(False)
        await speak(voice)
        assert not app.db.one("SELECT * FROM runs")

    async def test_answer_starts_before_the_text_is_complete(self, app, voice):
        """Speech follows the stream, sentence by sentence."""
        for event in (("run.created", {"id": "r1", "text": "hello", "source": "voice"}), ("run.delta", {"run_id": "r1", "text": "First sentence is here. Sec"})):
            app.bus.publish(event[0], **event[1])
        await asyncio.sleep(0.1)
        assert [t for _, t in voice.tts.said] == ["First sentence is here."]
        app.bus.publish("run.delta", run_id="r1", text="ond one.")
        app.bus.publish("run.finished", run_id="r1", status="done", text="First sentence is here. Second one.", source="voice")
        await settle(voice)
        assert [t for _, t in voice.tts.said] == ["First sentence is here.", "Second one."]

    async def test_missing_model_says_what_to_do(self, app, voice):
        app.settings.update({"voice": {"stt": {"model": "medium"}}})
        await asyncio.sleep(0.05)
        voice.talk(True)
        voice.talk(False)
        await speak(voice)
        assert "not downloaded yet" in voice.problem


class TestStopping:
    async def test_interrupting_speech(self, app, voice):
        voice.host.slow = 5
        voice.say("One long sentence. Another one. And a third.")
        await asyncio.sleep(0.05)
        assert voice.state == "speaking"
        started = time.monotonic()
        voice.quiet()
        await settle(voice)
        assert time.monotonic() - started < 0.5 and [k for k, _ in voice.host.played] == ["cut"] and voice.state != "speaking"

    async def test_saying_stop_everything_ends_a_running_task(self, app, voice, fleet):
        fleet.scripts["g1"] = [{"slow": 0.1, "text": "word " * 100}]
        long = app.orchestrator.submit("write a very long story about the sea")
        await asyncio.sleep(0.1)
        voice.fake_stt.heard = ["Stop everything."]
        voice.talk(True)
        voice.talk(False)
        await speak(voice)
        assert app.db.one("SELECT status FROM runs WHERE id=?", (long.id,))["status"] == "cancelled"
        assert voice.tts.said[-1][1] == "Stopped."

    async def test_emergency_stop_silences(self, app, voice):
        voice.host.slow = 5
        voice.say("A sentence that takes a while.")
        await asyncio.sleep(0.05)
        app.estop.trigger("test")
        await settle(voice)
        assert [k for k, _ in voice.host.played] == ["cut"]


class TestSameRulesAsText:
    async def test_spoken_yes_never_approves(self, app, voice, fleet):
        """Scenario 10: voice uses the same tools and the same approvals as text."""
        (app.work / "old.txt").write_text("x")
        fleet.scripts["g1"] = [{"tool": "file_delete", "args": {"path": "old.txt"}}, {"text": "I cannot approve that for you."}]
        voice.fake_stt.heard = ["please delete the file old.txt from my work folder"]
        voice.talk(True)
        voice.talk(False)
        await speak(voice, silence=12)
        assert [p["tool"] for p in app.permissions.pending()] == ["file_delete"]
        assert "approval" in voice.tts.said[-1][1]
        voice.fake_stt.heard = ["yes, I approve"]
        voice.talk(True)
        voice.talk(False)
        await speak(voice)
        assert len(app.permissions.pending()) == 1 and (app.work / "old.txt").exists()
        app.permissions.resolve(app.permissions.pending()[0]["id"], False)

    async def test_voice_continues_the_open_conversation(self, app, voice, fleet):
        fleet.scripts["g1"] = [{"text": "Noted."}, {"text": "You said tea."}]
        first = app.orchestrator.submit("I like tea, remember that for this chat only please")
        await first.task
        voice.fake_stt.heard = ["What do I like?"]
        voice.talk(True)
        voice.talk(False)
        await speak(voice)
        rows = app.db.query("SELECT DISTINCT conversation_id FROM runs")
        assert len(rows) == 1 and "I like tea" in str(fleet.requests[-1]["body"])


class TestHandsFree:
    async def test_custom_wake_phrase_in_the_transcript(self, app, voice, fleet):
        app.settings.update({"voice": {"mode": "wake_word", "wake_engine": "transcript", "wake_phrases": ["computer"]}})
        await asyncio.sleep(0.05)
        voice.fake_stt.heard = ["I told him to open the window", "Computer, what time is it?"]
        await speak(voice)
        assert not app.db.one("SELECT * FROM runs")  # people talking to each other is neither sent nor stored
        await speak(voice)
        assert app.db.one("SELECT text FROM runs")["text"] == "what time is it?"

    async def test_wake_word_then_follow_up_without_it(self, app, voice, monkeypatch):
        class Wake:
            def __init__(self, path): self.next = 0.0
            def reset(self): self.next = 0.0
            def feed(self, block): return self.next

        monkeypatch.setattr("jarvis.voice.service.WakeWord", Wake)
        monkeypatch.setattr(voice.models, "wake_file", lambda name: Path("x"))
        app.settings.update({"voice": {"mode": "wake_word", "follow_up_s": 2}})
        await asyncio.sleep(0.05)
        await speak(voice)
        assert voice.fake_stt.calls == 0 and voice.host.is_open
        voice._wake.next = 0.9
        voice.push(LOUD)
        await asyncio.sleep(0.02)
        assert voice.state == "listening"
        voice.fake_stt.heard = ["what time is it"]
        await speak(voice)
        await asyncio.sleep(0.35)
        assert voice.state == "listening"  # a follow-up needs no wake word
        await speak(voice)
        assert app.db.scalar("SELECT count(*) FROM runs") == 2

    async def test_own_voice_is_not_heard_through_the_speaker(self, app, voice):
        app.settings.update({"voice": {"mode": "continuous"}})
        await asyncio.sleep(0.05)
        voice.host.slow = 0.4
        voice.fake_stt.heard = ["echo"]
        voice.say("This is a long answer.")
        await asyncio.sleep(0.05)
        for _ in range(20):
            voice.push(LOUD)
        await asyncio.sleep(0.2)
        assert voice.fake_stt.calls == 0

    async def test_muting_closes_the_microphone(self, app, voice):
        app.settings.update({"voice": {"mode": "continuous"}})
        await asyncio.sleep(0.05)
        assert voice.host.is_open and voice.status()["microphone"]
        voice.set_muted(True)
        assert not voice.host.is_open and voice.state == "off" and not voice.status()["microphone"]


class TestBrowserAudio:
    async def test_microphone_and_speaker_of_the_control_panel(self, app, voice):
        sent = []
        app.settings.update({"voice": {"audio": "browser"}})
        await asyncio.sleep(0.05)
        link = BrowserLink(lambda header, data: sent.append((header["type"], header.get("on"), len(data or b""))))
        voice.attach(link)
        voice.fake_stt.heard = ["what time is it"]
        voice.talk(True)
        assert ("capture", True, 0) in sent
        voice.talk(False)
        for _ in range(8):
            voice.push(LOUD)
        for _ in range(14):
            voice.push(QUIET)
        await asyncio.sleep(0.3)
        assert sent[-1] == ("play", None, 200) and voice.state == "speaking"
        link.played(1)
        await settle(voice)
        assert voice.state == "idle" and not voice.host.opened

    async def test_without_any_microphone(self, app, voice):
        app.settings.update({"voice": {"audio": "browser"}})
        await asyncio.sleep(0.05)
        voice.talk(True)
        assert "No microphone" in voice.problem and voice.state == "idle"


class TestRemoteSpeechService:
    async def test_used_only_when_private_data_may_leave(self, app, voice, fleet):
        app.settings.update({"voice": {"stt": {"engine": "openai", "provider": "fast", "model": "whisper-x"}}})
        await asyncio.sleep(0.05)
        voice.talk(True)
        voice.talk(False)
        await speak(voice)
        assert app.db.one("SELECT text FROM runs")
        app.settings.update({"routing": {"local_only": True}})
        voice.talk(True)
        voice.talk(False)
        await speak(voice)
        assert "keep private data on this computer" in voice.problem and app.db.scalar("SELECT count(*) FROM runs") == 1

    async def test_a_public_address_is_not_local_because_the_settings_say_so(self, app, voice, fleet):
        providers = [p.model_dump(mode="json") for p in app.settings.current.providers]
        next(p for p in providers if p["id"] == "fast").update(locality="local", base_url="https://speech.example.com/v1")
        app.settings.update({"providers": providers, "routing": {"local_only": True}, "voice": {"stt": {"engine": "openai", "provider": "fast", "model": "whisper-x"}}})
        await asyncio.sleep(0.05)
        voice.talk(True)
        voice.talk(False)
        await speak(voice)
        assert "keep private data on this computer" in voice.problem and not app.db.one("SELECT text FROM runs")


class TestText:
    def test_answers_are_made_speakable(self):
        out = speakable("## Result\n- **Two** bugs in `a.py`\n- see [docs](https://x.y/z) [1]\n```py\nprint(1)\n```\nMore at https://www.example.com/a?b=c")
        assert out == "Result. Two bugs in a.py. see docs. The code is on the screen. More at example.com"

    def test_sentences(self):
        assert split_sentences("Version 3.5 is out. Use e.g. notes.txt now! ठीक है। Done") == (["Version 3.5 is out.", "Use e.g. notes.txt now!", "ठीक है।", "Done"], "")
        assert split_sentences("Half a sent", final=False) == ([], "Half a sent")

    @pytest.mark.parametrize("text, rest", [("Hey Jarvis, open Chrome", "open Chrome"), ("Jarvis open Chrome", "open Chrome"), ("जार्विस, क्रोम खोलो", "क्रोम खोलो"), ("Jarvis.", ""), ("ok jarvis stop", "stop")])
    def test_wake_phrase_is_removed(self, text, rest):
        assert strip_wake(text, ["jarvis"]) == (True, rest)

    def test_name_inside_a_sentence_is_not_a_call(self):
        assert strip_wake("I watched Jarvis in a film", ["jarvis"])[0] is False

    def test_voice_choice(self):
        voices = FakeTts().voices()
        assert [choose(voices, x).id for x in ("en", "hinglish", "hi")] == ["gb", "in", "hi"]
        assert choose(voices, "en", "in").id == "in" and choose(voices[:2], "hi") is None

    def test_hotkeys(self):
        assert parse_hotkey("ctrl+alt+x") == (3, 0x58) and parse_hotkey("ctrl+f9") == (2, 0x78)
        assert parse_hotkey("x") is None and parse_hotkey("ctrl+hello") is None


class TestEndOfSpeech:
    def test_short_pause_does_not_cut(self):
        u = Utterance(0.5, 700, 20)
        assert [u.add(LOUD, p) for p in [0.9] * 5 + [0.1] * 5 + [0.9] * 3] == [""] * 13
        assert [u.add(QUIET, 0.0) for _ in range(9)][-1] == "end"

    def test_detector_without_model_follows_the_background(self):
        ear = SpeechDetector(None)
        noisy = np.random.default_rng(2).normal(0, 800, BLOCK).astype(np.int16)
        for _ in range(400):
            level = ear.feed(noisy)
        assert level < 0.5 and ear.feed(LOUD) > 0.5


class TestDownloads:
    async def test_checksum_resume_and_cancel(self, tmp_path, mock):
        import hashlib

        import httpx

        from jarvis.core.download import DownloadError, fetch

        data = bytes(range(256)) * 4000
        seen = []

        def handler(request):
            seen.append(request.headers.get("range"))
            if start := request.headers.get("range"):
                offset = int(start[6:-1])
                return httpx.Response(206, content=data[offset:])
            return httpx.Response(200, content=data)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            target = tmp_path / "m.bin"
            (tmp_path / "m.bin.part").write_bytes(data[:1000])
            await fetch("https://x.example/m", target, sha256=hashlib.sha256(data).hexdigest(), client=client)
            assert target.read_bytes() == data and seen == ["bytes=1000-"]
            with pytest.raises(DownloadError, match="checksum"):
                await fetch("https://x.example/m", tmp_path / "bad.bin", sha256="0" * 64, client=client)
            assert not (tmp_path / "bad.bin").exists() and not (tmp_path / "bad.bin.part").exists()


@pytest.mark.speech_models
class TestRealModels:
    """Synthetic speech in, text out, with the real recognizers."""

    @pytest.fixture
    def folder(self):
        return Path(os.environ["JARVIS_SPEECH_MODELS"])

    @staticmethod
    def spoken(text, voice="en-gb"):
        from jarvis.voice.audio import resample
        from jarvis.voice.speak import _espeak

        sound, rate = _espeak().render(text, voice, 0.95)
        sound = resample(sound, rate, 16000)
        noise = np.random.default_rng(3).normal(0, 30, len(sound) + 40000)
        noise[24000 : 24000 + len(sound)] += sound
        return noise.clip(-32768, 32767).astype(np.int16)

    def test_wake_word(self, folder):
        from jarvis.voice.listen import WakeWord

        wake = WakeWord(folder / "wake" / "hey_jarvis_v0.1.onnx")

        def best(text):
            wake.reset()
            sound = self.spoken(text)
            return max(wake.feed(sound[i : i + BLOCK]) for i in range(0, len(sound) - BLOCK, BLOCK))

        assert best("Hey Jarvis") > 0.9 and best("Hey Jarvis, open notepad") > 0.9
        assert best("Please close the door") < 0.1 and best("The service was very good") < 0.1

    async def test_from_sound_to_action(self, app, folder, monkeypatch):
        """'Hey Jarvis' wakes it, the sentence is understood, and the answer is spoken."""
        (app.paths.models / "speech").rmdir() if (app.paths.models / "speech").exists() else None
        (app.paths.models / "speech").symlink_to(folder, target_is_directory=True)
        voice = app.voice
        voice.host, voice.tts = FakeHost(), FakeTts()
        voice.engines = {"sapi": voice.tts}
        app.settings.update({"voice": {"mode": "wake_word", "follow_up_s": 0}})
        await asyncio.sleep(1.5)
        assert not voice.problem, voice.problem
        sound = np.concatenate([self.spoken("Hey Jarvis"), self.spoken("What time is it?")])
        for i in range(0, len(sound) - BLOCK, BLOCK):
            voice.push(sound[i : i + BLOCK])
            await asyncio.sleep(0.005)
        await settle(voice, 40)
        assert "time" in app.db.one("SELECT text FROM runs")["text"].lower()
        assert voice.tts.said[-1][1].startswith("It is")


def test_wav_helper_keeps_rate(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(LOUD.tobytes())
    with wave.open(str(tmp_path / "a.wav")) as back:
        assert back.getframerate() == 16000
