"""Downloads the real speech models through JARVIS itself and holds a conversation with them.

Needs the internet and about 700 MB. Set JARVIS_LIVE_SPEECH to the folder that keeps the models.
"""

import asyncio
import os
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.live_speech
MODELS = (("wake", "hey_jarvis_v0.1"), ("stt", "small"), ("tts", "en_GB-alan-medium"), ("tts", "hi_IN-priyamvada-medium"))


@pytest.fixture
async def voice(app):
    folder = Path(os.environ["JARVIS_LIVE_SPEECH"]).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    app.voice.models.folder = folder
    for kind, item in MODELS:
        where = {"wake": app.voice.models.wake_file, "stt": app.voice.models.stt_folder, "tts": app.voice.models.voice_file}[kind]
        if where(item):
            continue
        job = app.voice.models.download(kind, item)
        while app.voice.models.jobs[job]["status"] == "running":
            await asyncio.sleep(0.2)
        assert app.voice.models.jobs[job]["status"] == "done", app.voice.models.jobs[job]
    await app.voice.refresh()
    return app.voice


def say(voice, text, language):
    from jarvis.voice.audio import resample

    engine, info = voice.pick(language)
    assert engine.id == "piper", info
    sound, rate = engine.render(text, info.id, 1.0)
    sound = resample(sound, rate, 16000)
    noise = np.random.default_rng(3).normal(0, 25, len(sound) + 24000)
    noise[8000 : 8000 + len(sound)] += sound
    return noise.clip(-32768, 32767).astype(np.int16)


@pytest.mark.parametrize("text", ["Open VS Code.", "Search my Java project for authentication bugs.", "Check git status in PowerShell.", "Stop everything.", "Set the volume to thirty percent."])
async def test_english(voice, text, record_property):
    heard = await voice._recognize(say(voice, text, "en"))
    record_property("heard", f"{text} -> {heard.text} ({heard.ms:.0f} ms)")
    wanted = {w.strip(".").lower() for w in text.split()}
    got = {w.strip(".,!").lower() for w in heard.text.replace("30%", "thirty percent").split()}
    assert len(wanted & got) >= len(wanted) * 0.7, heard.text


@pytest.mark.parametrize("text, word", [("क्रोम खोलो", "क्रोम"), ("आवाज़ तीस प्रतिशत करो", "प्रतिशत"), ("मेरी स्क्रीन पर क्या है", "स्क्रीन"), ("डाउनलोड फ़ोल्डर खोलो", "डाउनलोड"), ("सब कुछ बंद करो", "बंद"), ("कल दिल्ली में मौसम कैसा रहेगा", "मौसम")])
async def test_hindi(voice, text, word, record_property):
    from jarvis.agents.intent import parse

    heard = await voice._recognize(say(voice, text, "hi"))
    intent = parse(heard.text)
    record_property("heard", f"{text} -> {heard.text} [{heard.language}] ({heard.ms:.0f} ms) rule={intent.rule} steps={[(s.tool, s.args) for s in intent.steps]}")
    assert heard.language == "hi" and heard.text


async def test_wake_word_in_a_natural_voice(voice, record_property):
    from jarvis.voice.listen import BLOCK, WakeWord

    wake = WakeWord(voice.models.wake_file("hey_jarvis_v0.1"))
    scores = {}
    for text in ("Hey Jarvis.", "Hey Jarvis, open notepad.", "Hey Jarvis what time is it?", "Please close the door.", "The service was nervous."):
        wake.reset()
        sound = say(voice, text, "en")
        scores[text] = max(wake.feed(sound[i : i + BLOCK]) for i in range(0, len(sound) - BLOCK, BLOCK))
    record_property("scores", str({k: round(v, 3) for k, v in scores.items()}))
    values = list(scores.values())
    assert min(values[:3]) > 0.3 and max(values[3:]) < 0.3, scores
