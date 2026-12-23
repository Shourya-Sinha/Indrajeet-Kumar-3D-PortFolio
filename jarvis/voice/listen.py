"""Hearing: wake word, speech detection and transcription. All of it runs on this computer.

Audio is always 16 kHz mono int16, in blocks of 1280 samples (80 ms).
"""

from __future__ import annotations

import os
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

RATE, BLOCK = 16_000, 1280
Audio = np.ndarray

# What Whisper tends to "hear" in noise or silence.
_IMAGINED = re.compile(r"^\W*(?:thank you|thanks for watching|thanks|you|bye|okay|subtitles by.*|please subscribe.*|धन्यवाद|शुक्रिया|सब्सक्राइब.*)\W*$", re.I)
# What the recognizer should expect, per language. Measured with synthetic voices: English names make Hindi
# worse (they get repeated in a loop), while typical Hindi commands make it clearly better.
_EXPECT: dict[str, dict[str, str]] = {
    "en": {"hotwords": "Jarvis, VS Code, Chrome, Notepad, PowerShell, GitHub"},
    "hi": {"initial_prompt": "जार्विस, क्रोम खोलो। वीएस कोड खोलो। नोटपैड बंद करो। वॉल्यूम कम करो। आवाज़ तीस प्रतिशत करो। डाउनलोड फ़ोल्डर खोलो। सेव बटन पर क्लिक करो। स्क्रीन पर क्या है? टेस्ट चलाओ। गिट स्टेटस चेक करो। सब कुछ बंद करो। सब रोक दो।"},
}


def _session(path: Path) -> Any:
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1  # small models: more threads only burn CPU
    options.log_severity_level = 3
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


class WakeWord:
    """The openWakeWord pipeline: sound -> mel spectrogram -> speech features -> one score per block."""

    def __init__(self, model: Path) -> None:
        self._mel = _session(model.parent / "melspectrogram.onnx")
        self._embed = _session(model.parent / "embedding_model.onnx")
        self._model = _session(model)
        entry = self._model.get_inputs()[0]
        self._input, self._frames = entry.name, int(entry.shape[1])
        self._mel_input, self._embed_input = self._mel.get_inputs()[0].name, self._embed.get_inputs()[0].name
        self.reset()

    def reset(self) -> None:
        self._tail = np.zeros(480, np.float32)
        self._mels = np.ones((76, 32), np.float32)
        self._features = np.zeros((self._frames, 96), np.float32)
        self._seen = 0

    def feed(self, block: Audio) -> float:
        sound = np.concatenate([self._tail, block.astype(np.float32)])
        self._tail = sound[-480:]
        mel = self._mel.run(None, {self._mel_input: sound[None]})[0].squeeze() / 10 + 2
        self._mels = np.vstack([self._mels, mel])[-120:]
        feature = self._embed.run(None, {self._embed_input: self._mels[-76:][None, :, :, None].astype(np.float32)})[0].reshape(1, 96)
        self._features = np.vstack([self._features, feature])[-self._frames :]
        self._seen += 1
        score = float(self._model.run(None, {self._input: self._features[None].astype(np.float32)})[0].ravel()[0])
        return score if self._seen > 5 else 0.0  # the first blocks have no history yet


class SpeechDetector:
    """Is someone speaking? Silero VAD when its file is there, otherwise loudness against the background."""

    def __init__(self, model: Path | None) -> None:
        self._net = _session(model) if model else None
        self.reset()

    def reset(self) -> None:
        self._h = self._c = np.zeros((2, 1, 64), np.float32)
        self._floor = 120.0
        self._rest = np.zeros(0, np.float32)

    def feed(self, block: Audio) -> float:
        """Probability between 0 and 1 for this block."""
        loudness = float(np.sqrt(np.mean(np.square(block.astype(np.float32))))) if len(block) else 0.0
        # The background level falls quickly and rises slowly, so speech does not raise it.
        self._floor = max(20.0, min(loudness, self._floor * 1.01) if loudness > self._floor else self._floor * 0.9 + loudness * 0.1)
        if self._net is None:
            return min(1.0, max(0.0, (loudness / self._floor - 1.8) / 3))
        if loudness < 25:
            return 0.0
        sound, best = np.concatenate([self._rest, block.astype(np.float32) / 32768]), 0.0
        while len(sound) >= 480:
            out, self._h, self._c = self._net.run(None, {"input": sound[:480][None], "sr": np.array(RATE, np.int64), "h": self._h, "c": self._c})
            best, sound = max(best, float(out.ravel()[0])), sound[480:]
        self._rest = sound
        return best


class Utterance:
    """Collects one spoken request and decides when it is over."""

    def __init__(self, threshold: float, silence_ms: int, max_s: float, preroll: list[Audio] | None = None, wait_s: float = 6.0, least: int = 2) -> None:
        self.blocks = list(preroll or [])
        self._threshold, self._silence_blocks = threshold, max(2, round(silence_ms / 80))
        self.limit, self._wait_blocks = round(max_s * RATE / BLOCK), round(wait_s * RATE / BLOCK)
        self.spoken = self.quiet = self.count = 0  # blocks with speech, silent blocks since then, all blocks
        self._least = least

    @property
    def enough(self) -> bool:
        """Was that speech, not a click or the end of the wake word?"""
        return self.spoken >= self._least

    def add(self, block: Audio, speech: float) -> str:
        """'' while it goes on, 'end' when the speaker finished, 'nothing' when nobody spoke."""
        self.blocks.append(block)
        self.count += 1
        # Ending needs a clearer silence than starting needs speech, so a soft word does not cut the sentence.
        if speech >= (self._threshold if not self.spoken else self._threshold * 0.7):
            self.spoken += 1
            self.quiet = 0
        else:
            self.quiet += 1
        if self.quiet >= self._silence_blocks:
            if self.enough:
                return "end"
            self.spoken = 0
        if not self.enough and self.count >= self._wait_blocks:
            return "nothing"
        return "end" if self.count >= self.limit else ""

    def sound(self) -> Audio:
        return np.concatenate(self.blocks) if self.blocks else np.zeros(0, np.int16)


@dataclass(slots=True)
class Transcript:
    text: str
    language: str = ""
    ms: float = 0.0
    engine: str = ""


def _whisper(*args: Any, **options: Any) -> Any:
    """Whisper always looks at 30 seconds, most of it silence for a spoken command. Looking only at the part
    with sound gives the same text four to six times faster. The first look is also reused after it was
    needed to find the language."""
    from faster_whisper import WhisperModel

    class Short(WhisperModel):
        frames = 3000
        _last: tuple[int, Any] = (0, None)

        def encode(self, features: Any) -> Any:
            window = min(3000, max(800, (int(self.frames * 1.3) + 399) // 200 * 200))
            part = np.ascontiguousarray(features[..., :window])
            key = hash(part[..., : max(1, self.frames - 2)].tobytes())
            if self._last[0] != key or self._last[1] is None:
                self._last = (key, super().encode(part))
            return self._last[1]

    return Short(*args, **options)


_CLOSE = 0.35  # difference of the average confidence at which two readings are about equally likely


class LocalStt:
    """Whisper through CTranslate2. Loaded when first needed and kept."""

    def __init__(self, folder: Path, device: str = "auto") -> None:
        started = time.perf_counter()
        cores = os.cpu_count() or 4
        self.device, kind = device, "default"
        if device in ("auto", "cuda"):
            try:
                import ctranslate2

                self.device = "cuda" if ctranslate2.get_cuda_device_count() else "cpu"
            except (ImportError, RuntimeError):
                self.device = "cpu"
        kind = "int8_float16" if self.device == "cuda" else "int8"
        try:
            self._model = _whisper(str(folder), device=self.device, compute_type=kind, cpu_threads=max(2, min(8, cores // 2 if cores > 4 else cores)))
        except (RuntimeError, ValueError):
            if self.device != "cuda":
                raise
            self.device = "cpu"  # a GPU without its CUDA libraries is common: the CPU works everywhere
            self._model = _whisper(str(folder), device="cpu", compute_type="int8", cpu_threads=max(2, cores // 2))
        self.load_ms = (time.perf_counter() - started) * 1000

    def transcribe(self, sound: Audio, language: str = "auto", *, draft: bool = False, known: Callable[[str], bool] = lambda _text: False) -> Transcript:
        """`known` tells whether a text is a complete command, which helps to choose between two readings."""
        started = time.perf_counter()
        audio = sound.astype(np.float32) / 32768
        peak = float(np.abs(audio).max()) if len(audio) else 0.0
        if 0 < peak < 0.3:
            audio = audio * min(8.0, 0.5 / peak)  # quiet microphones are common
        self._model.frames = len(audio) // 160
        if not len(audio):
            return Transcript("", "", 0.0, "faster-whisper")
        if language == "auto":
            text, language = self._either(audio, draft, known)
        else:
            text, _score = self._decode(audio, language, draft)
        return Transcript(self._clean(text, len(audio), peak), language, (time.perf_counter() - started) * 1000, "faster-whisper")

    def _either(self, audio: np.ndarray, draft: bool, known: Callable[[str], bool]) -> tuple[str, str]:
        """(text, language) for an owner who speaks English and Hindi. A short Hindi command is often taken for Bengali,
        Russian or Japanese, and a short English one for German, so the question is only: is this English? When that is
        unsure, both are tried, and a complete command counts more than a slightly better score."""
        english = dict(self._model.detect_language(audio)[2]).get("en", 0.0)
        first, second = ("en", "hi") if english >= 0.5 else ("hi", "en")
        text, score = self._decode(audio, first, draft)
        unsure = 0.25 < english < 0.75
        short = len(audio) < 4 * RATE and 0.02 < english < 0.9
        if draft or not (unsure or (short and not known(text))):
            return text, first
        other, other_score = self._decode(audio, second, draft)
        if known(text) != known(other):
            better = other_score > score - _CLOSE if known(other) else other_score - _CLOSE > score
        else:
            better = unsure and other_score > score
        return (other, second) if better else (text, first)

    def _decode(self, audio: np.ndarray, language: str, draft: bool) -> tuple[str, float]:
        """(text, average confidence). A looping result is decoded again without hints."""
        tokens = min(224, 24 + round(len(audio) / RATE * 22))  # nobody speaks faster than this
        for hints in (_EXPECT.get(language, {}), {}):
            segments, _info = self._model.transcribe(
                audio, language=language, beam_size=1 if draft else 3, condition_on_previous_text=False, without_timestamps=True, temperature=0.0 if draft else [0.0, 0.3], max_new_tokens=tokens, **hints
            )
            kept = [s for s in segments if not (s.no_speech_prob > 0.6 and s.avg_logprob < -0.8)]
            text = " ".join(t for s in kept if (t := s.text.strip()))
            if not loops(text):
                return text, sum(s.avg_logprob for s in kept) / len(kept) if kept else -9.0
        return "", -9.0

    @staticmethod
    def _clean(text: str, samples: int, peak: float) -> str:
        return "" if _IMAGINED.match(text) and (samples < RATE or peak < 0.02) else text


def loops(text: str) -> bool:
    """Whisper sometimes gets stuck and repeats a word or phrase."""
    found = [w.strip(" .,!?।").lower() for w in text.split()]
    return any(len(found) >= size * 4 and found[-size * 4 :] == found[-size:] * 4 for size in (1, 2, 3)) or bool(re.search(r"(.{2,12}?)\1{4,}", text))


_CALL = r"^\W*(?:(?:hey|hi|ok|okay|hello|हे|हेय|हाय|ओके|सुनो|suno)\W+)"
# Whisper writes the name in several ways.
_SPELLINGS = ("jarvis", "javis", "jervis", "jarvish", "जार्विस", "जार्विश", "जारविस", "जर्विस", "जॉर्विस")


def strip_wake(text: str, phrases: list[str], *, certain: bool = False) -> tuple[bool, str]:
    """(was JARVIS addressed, the rest of the sentence). `certain`: the wake word model already heard the name,
    so a greeting followed by one unknown word is the name, misspelled."""
    names = sorted({p.strip().lower() for p in phrases if p.strip()} | set(_SPELLINGS), key=len, reverse=True)
    name = "|".join(re.escape(n) for n in names)
    match = re.match(rf"{_CALL}?(?:{name})(?:'?s)?(?=[\s,.!?।:-]|$)[\s,.!?।:-]*", text, re.I)
    if not match and certain:
        match = re.match(rf"{_CALL}[^\s,.!?।:]+[\s,.!?।:-]*", text, re.I)
    return (True, text[match.end() :].strip()) if match else (certain, text.strip())


class Preroll(deque):
    """The last moments before listening started, so the first syllable is not lost."""

    def __init__(self, seconds: float) -> None:
        super().__init__(maxlen=max(1, round(seconds * RATE / BLOCK)))
