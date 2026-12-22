"""Speaking: engines that turn text into sound, and making answers fit to be read aloud."""

from __future__ import annotations

import ctypes
import re
import sys
import threading
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np

from .models import SpeechModels, has

if TYPE_CHECKING:
    from .listen import Audio

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def speakable(text: str) -> str:
    """What to say for an answer that was written for the screen."""
    text = re.sub(r"```[\s\S]*?(?:```|$)", " The code is on the screen. ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://(?:www\.)?([^\s/)]+)\S*", r"\1", text)
    text = re.sub(r"^\s*\|.*\|\s*$", " ", text, flags=re.M)
    text = re.sub(r"^\s{0,3}(?:#{1,6}|[-*+•]|\d+[.)])\s+", "", text, flags=re.M)
    text = re.sub(r"\[\d+\]", "", text)
    text = re.sub(r"[*_`~#>|]+", "", text)
    text = re.sub(r"([^\s.!?।:;,])[ \t]*\n+", r"\1. ", text)
    return re.sub(r"\s+", " ", text).strip()


def split_sentences(text: str, *, final: bool = True) -> tuple[list[str], str]:
    """(complete sentences, the unfinished rest). Keeps 3.5, e.g. and file.txt in one piece."""
    out, start = [], 0
    for match in re.finditer(r"[.!?।]+[\"')\]]*(?=\s)|\n+", text):
        piece = text[start : match.end()].strip()
        if re.search(r"(?:^|\s)(?:e\.g|i\.e|etc|mr|mrs|dr|vs|no|approx|\d+)\.$", piece, re.I) and not text[match.end() :].strip()[:1].isupper():
            continue
        if len(piece) < 2:
            continue
        out.append(piece)
        start = match.end()
    rest = text[start:]
    if final and rest.strip():
        out.append(rest.strip())
        rest = ""
    return out, rest


def language_of(text: str) -> str:
    return "hi" if _DEVANAGARI.search(text) else "en"


@dataclass(slots=True, frozen=True)
class VoiceInfo:
    id: str
    name: str
    language: str  # "en-IN"
    engine: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


class Engine(Protocol):
    id: str

    def voices(self) -> list[VoiceInfo]: ...
    def render(self, text: str, voice: str, rate: float) -> tuple[Audio, int]: ...  # samples, samples per second


class SapiEngine:
    """The voices of Windows, including the newer ones Windows hides from older programs."""

    id = "sapi"
    _CATEGORIES = (r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\Voices", r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices", r"HKEY_CURRENT_USER\SOFTWARE\Microsoft\Speech_OneCore\Voices")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._listed: list[VoiceInfo] | None = None

    @staticmethod
    def _create(name: str) -> Any:
        import comtypes
        import comtypes.client

        try:
            comtypes.CoInitialize()
        except OSError:
            pass  # this worker thread already has COM, in the other mode; that works too
        return comtypes.client.CreateObject(name, dynamic=True)

    def _tokens(self) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for path in self._CATEGORIES:
            try:
                category = self._create("SAPI.SpObjectTokenCategory")
                category.SetId(path, False)
                tokens = category.EnumerateTokens()
                for index in range(tokens.Count):
                    token = tokens.Item(index)
                    found.setdefault(token.Id, token)
            except OSError:
                continue  # that list does not exist on this computer
        return found

    def voices(self) -> list[VoiceInfo]:
        with self._lock:
            if self._listed is None:
                listed, names = [], set()
                for token_id, token in self._tokens().items():
                    name = token.GetDescription()
                    if name.split(" - ")[0] in names:
                        continue
                    names.add(name.split(" - ")[0])
                    code = int(str(token.GetAttribute("Language")).split(";")[0] or "409", 16)
                    listed.append(VoiceInfo(token_id, name, _LANGUAGES.get(code, f"x-{code:04x}"), self.id))
                self._listed = listed
            return self._listed

    def render(self, text: str, voice: str, rate: float) -> tuple[Audio, int]:
        with self._lock:
            speaker, memory = self._create("SAPI.SpVoice"), self._create("SAPI.SpMemoryStream")
            if voice and (token := self._tokens().get(voice)):
                speaker.Voice = token
            memory.Format.Type = 22  # 22 kHz, 16 bit, mono
            speaker.AudioOutputStream = memory
            speaker.Rate = round(max(-10, min(10, (rate - 1) * 10)))
            speaker.Speak(text, 16)  # 16: the text is plain, never markup
            return np.frombuffer(bytes(bytearray(memory.GetData())), np.int16), 22050


_LANGUAGES = {0x409: "en-US", 0x809: "en-GB", 0x4009: "en-IN", 0xC09: "en-AU", 0x1009: "en-CA", 0x439: "hi-IN", 0x445: "bn-IN", 0x449: "ta-IN", 0x407: "de-DE", 0x40C: "fr-FR", 0x40A: "es-ES", 0xC0A: "es-ES"}


class PiperEngine:
    """Neural voices that run on this computer. Optional, because piper is GPL-3.0."""

    id = "piper"

    def __init__(self, models: SpeechModels) -> None:
        self._models = models
        self._loaded: dict[str, Any] = {}

    def voices(self) -> list[VoiceInfo]:
        return [VoiceInfo(v["id"], v["label"], v["id"].split("-")[0].replace("_", "-"), self.id) for v in self._models.status()["tts"]["voices"] if v["installed"]]

    def render(self, text: str, voice: str, rate: float) -> tuple[Audio, int]:
        from piper import PiperVoice, SynthesisConfig

        if voice not in self._loaded:
            path = self._models.voice_file(voice)
            if path is None:
                raise RuntimeError(f"The voice {voice} is not downloaded.")
            self._loaded = {voice: PiperVoice.load(str(path))}  # one voice in memory at a time
        chunks = list(self._loaded[voice].synthesize(text, SynthesisConfig(length_scale=1 / rate)))
        if not chunks:
            return np.zeros(0, np.int16), 22050
        return np.concatenate([np.frombuffer(c.audio_int16_bytes, np.int16) for c in chunks]), chunks[0].sample_rate


class EspeakEngine:
    """A small robotic voice for Linux, where Windows voices do not exist."""

    id = "espeak"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lib: Any = None
        self._rate = 22050
        self._parts: list[bytes] = []

    def _load(self) -> Any:
        if self._lib is None:
            import espeakng_loader

            lib = ctypes.CDLL(espeakng_loader.get_library_path())
            self._rate = lib.espeak_Initialize(2, 0, str(espeakng_loader.get_data_path()).encode(), 0)
            kind = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p)

            def collect(samples: Any, count: int, _events: Any) -> int:
                if samples and count:
                    self._parts.append(ctypes.string_at(samples, count * 2))
                return 0

            self._callback = kind(collect)
            lib.espeak_SetSynthCallback(self._callback)
            self._lib = lib
        return self._lib

    def voices(self) -> list[VoiceInfo]:
        return [VoiceInfo("en-gb", "eSpeak English", "en-GB", self.id), VoiceInfo("en-us", "eSpeak American English", "en-US", self.id), VoiceInfo("hi", "eSpeak Hindi", "hi-IN", self.id)]

    def render(self, text: str, voice: str, rate: float) -> tuple[Audio, int]:
        with self._lock:
            lib, self._parts = self._load(), []
            lib.espeak_SetVoiceByName((voice or "en-gb").encode())
            lib.espeak_SetParameter(1, int(160 * rate), 0)
            data = text.encode()
            lib.espeak_Synth(data, len(data) + 1, 0, 1, 0, 1, None, None)
            lib.espeak_Synchronize()
            return np.frombuffer(b"".join(self._parts), np.int16), self._rate


@lru_cache(maxsize=1)
def _espeak() -> EspeakEngine:
    return EspeakEngine()


def engines(models: SpeechModels) -> dict[str, Engine]:
    """The engines this computer has, best first."""
    out: dict[str, Engine] = {}
    if has("piper"):
        out["piper"] = PiperEngine(models)
    if sys.platform == "win32":
        out["sapi"] = SapiEngine()
    if has("espeakng_loader"):
        out["espeak"] = _espeak()
    return out


def choose(voices: list[VoiceInfo], language: str, wanted: str = "") -> VoiceInfo | None:
    """The owner's choice, else the best fit. Hinglish sounds best with an Indian English voice."""
    if wanted and (hit := next((v for v in voices if v.id == wanted), None)):
        return hit
    order = {"hi": ("hi-IN",), "hinglish": ("en-IN", "en-GB", "en-US", "en-AU"), "en": ("en-GB", "en-IN", "en-US", "en-AU", "en-CA")}[language]
    for code in order:
        if hit := next((v for v in voices if v.language == code), None):
            return hit
    return next((v for v in voices if v.language.startswith(language[:2])), None)


def voice_label(path: str) -> str:
    return Path(path.replace("\\", "/")).name
