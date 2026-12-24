"""Downloads the real speech models through JARVIS itself and holds a conversation with them.

Needs the internet and about 700 MB. Set JARVIS_LIVE_SPEECH to the folder that keeps the models.
"""

import asyncio
import os
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.live_speech
MODELS = (("wake", "hey_jarvis_v0.1"), ("stt", "small"), ("tts", "en_GB-northern_english_male-medium"), ("tts", "hi_IN-priyamvada-medium"), ("tts", "hi_IN-rohan-medium"))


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


ENGLISH = {
    "Open VS Code.": ("app_open", "Visual Studio Code"), "Open File Explorer.": ("app_open", "File Explorer"), "Check git status in PowerShell.": ("terminal_run", "git status"), "Set the volume to thirty percent.": ("volume", "30"),
    "Stop everything.": ("stop", ""), "Search my Java project for authentication bugs.": ("", ""),
}  # fmt: skip


async def test_english_commands(voice, record_property):
    """What counts is what JARVIS would do, not how the recognizer spells it. The voice sounds a little different every time, so one miss is allowed."""
    from jarvis.desktop.apps import locate
    from jarvis.voice.repair import understood

    menu = {t: t for t in ("Visual Studio Code", "Visual Studio 2026", "File Explorer", "Google Chrome", "Notepad", "Windows PowerShell")}
    lines, wrong = [], []
    for text, (tool, detail) in ENGLISH.items():
        heard = await voice._recognize(say(voice, text, "en"))
        _, intent = understood(heard.text)
        got = intent.control or (intent.steps[0].tool if intent.steps else "")
        args = str(list(intent.steps[0].args.values())) if intent.steps else ""
        if got == "app_open":
            args = locate(intent.steps[0].args["name"], menu)[0]
        lines.append(f"{text} -> {heard.text} -> {got} {args} ({heard.ms:.0f} ms)")
        same = len({w.strip(".,!").lower() for w in heard.text.split()} & {w.strip(".").lower() for w in text.split()})
        if got != tool or detail not in args or (not tool and same < 5):
            wrong.append(lines[-1])
    record_property("heard", " || ".join(lines))
    assert len(wrong) <= 1 and not any(line.startswith("Stop") for line in wrong)


HINDI = {
    "क्रोम खोलो": "app_open", "वीएस कोड खोलो": "app_open", "नोटपैड खोलो": "app_open", "आवाज़ चालीस प्रतिशत करो": "volume", "वॉल्यूम बढ़ाओ": "volume", "डाउनलोड फ़ोल्डर खोलो": "path_open", "सब कुछ बंद करो": "stop", "सब रोक दो": "stop",
    "टेस्ट चलाओ": "project_test", "पावरशेल में गिट स्टेटस चेक करो": "terminal_run", "सेव बटन पर क्लिक करो": "ui_click", "मेरी स्क्रीन पर क्या है": "screen_look", "स्क्रीनशॉट लो": "screen_capture", "कितने बजे हैं": "clock",
    "कल दिल्ली में मौसम कैसा रहेगा": "weather", "मेरे प्रोजेक्ट में बग ढूंढो": "",
}  # fmt: skip


async def test_hindi_commands(voice, record_property):
    """Small models mishear some of it; this measures how many everyday commands still work."""
    from jarvis.voice.repair import understood

    good, bad, exact = [], [], 0
    for name in ("hi_IN-priyamvada-medium", "hi_IN-rohan-medium"):
        voice._app.settings.update({"voice": {"tts": {"voice_hi": name}}})
        for text, tool in HINDI.items():
            heard = await voice._recognize(say(voice, text, "hi"))
            meant, intent = understood(heard.text)
            got = intent.control or (intent.steps[0].tool if intent.steps else "")
            line = f"{text} -> {heard.text} -> {meant if meant != heard.text else '='} [{heard.language}] {got} {intent.steps[0].args if intent.steps else ''} ({heard.ms:.0f} ms)"
            (good if got == tool and heard.text else bad).append(line)
            exact += got == tool and [s.args for s in intent.steps] == [s.args for s in understood(text)[1].steps]
    record_property("understood", f"{len(good)} of {len(good) + len(bad)}, {exact} of them word for word as typed")
    record_property("not understood", " || ".join(bad))
    record_property("samples", " || ".join(good[:10]))
    assert len(good) >= len(HINDI) * 2 * 0.6 and exact >= len(HINDI) * 2 * 0.5
    assert not any(" power " in line for line in good + bad)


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
