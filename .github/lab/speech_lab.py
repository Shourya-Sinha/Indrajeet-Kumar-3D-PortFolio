"""Experiment: which Whisper options understand spoken Hindi and Hinglish commands best."""
import os, sys, time
from pathlib import Path

import numpy as np

os.environ["JARVIS_SECRETS"] = "file"
sys.path.insert(0, str(Path(__file__).parents[2]))
import asyncio
import tempfile

from jarvis.runtime import Jarvis
from jarvis.voice.audio import resample
from jarvis.voice.listen import LocalStt


def note(title, text):
    text = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::notice title={title}::{text[:3900]}")


SENTENCES = ["क्रोम खोलो", "वीएस कोड खोलो", "आवाज़ तीस प्रतिशत करो", "वॉल्यूम कम करो", "डाउनलोड फ़ोल्डर खोलो", "सब कुछ बंद करो", "सब रोक दो", "टेस्ट चलाओ",
             "पावरशेल में गिट स्टेटस चेक करो", "सेव बटन पर क्लिक करो", "मेरे जावा प्रोजेक्ट में ऑथेंटिकेशन बग ढूंढो", "स्क्रीन पर क्या है", "कल दिल्ली में मौसम कैसा रहेगा"]
NAMES = "Jarvis, VS Code, Chrome, Notepad, PowerShell, GitHub"
HI = "जार्विस, क्रोम खोलो। वॉल्यूम कम करो। डाउनलोड फ़ोल्डर खोलो। सब कुछ बंद करो। आवाज़ तीस प्रतिशत करो।"


async def main():
    app = Jarvis(tempfile.mkdtemp(), detect_hardware=False)
    await app.start()
    m = app.voice.models
    m.folder = Path("~/speech-models").expanduser()
    for kind, item in (("stt", "small"), ("tts", "hi_IN-priyamvada-medium"), ("tts", "hi_IN-rohan-medium")):
        if (m.stt_folder if kind == "stt" else m.voice_file)(item) is None:
            job = m.download(kind, item)
            while m.jobs[job]["status"] == "running":
                await asyncio.sleep(0.2)
            assert m.jobs[job]["status"] == "done", m.jobs[job]
    piper = app.voice.engines["piper"]
    stt = LocalStt(m.stt_folder("small"), "cpu")

    def sound(text, voice):
        s, r = piper.render(text, voice, 1.0)
        s = resample(s, r, 16000)
        n = np.random.default_rng(3).normal(0, 25, len(s) + 24000)
        n[8000 : 8000 + len(s)] += s
        return n.clip(-32768, 32767).astype(np.float32) / 32768

    base = {"beam_size": 3, "condition_on_previous_text": False, "without_timestamps": True, "temperature": [0.0, 0.3]}
    configs = {
        "auto plain": (None, {}),
        "auto names": (None, {"hotwords": NAMES}),
        "auto prompt-hi": (None, {"initial_prompt": HI}),
        "hi plain": ("hi", {}),
        "hi prompt-hi": ("hi", {"initial_prompt": HI}),
        "hi prompt-hi beam5": ("hi", {"initial_prompt": HI, "beam_size": 5}),
        "hi names": ("hi", {"hotwords": NAMES, "repetition_penalty": 1.2}),
    }
    for voice in ("hi_IN-priyamvada-medium", "hi_IN-rohan-medium"):
        clips = {t: sound(t, voice) for t in SENTENCES}
        for name, (language, extra) in configs.items():
            lines = []
            for text, audio in clips.items():
                stt._model.frames = len(audio) // 160
                started = time.perf_counter()
                segments, info = stt._model.transcribe(audio, language=language, **{**base, **extra})
                out = " ".join(s.text.strip() for s in segments)
                p = dict(info.all_language_probs or [])
                lines.append(f"{text} -> {out[:120]} | {info.language} en={p.get('en', 0):.2f} hi={p.get('hi', 0):.2f} ur={p.get('ur', 0):.2f} {(time.perf_counter() - started) * 1000:.0f}ms")
            note(f"{voice[6:12]} {name}", "\n".join(lines))
    await app.stop()


asyncio.run(main())
