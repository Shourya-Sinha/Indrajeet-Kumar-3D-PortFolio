"""Microphones and speakers of this computer, through PortAudio."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from ..core.extras import how_to_add
from .listen import BLOCK, RATE, Audio


class AudioError(Exception):
    """The message tells the owner what to check."""


def resample(sound: Audio, source: int, target: int) -> Audio:
    if source == target or not len(sound):
        return sound
    count = round(len(sound) * target / source)
    data = sound.astype(np.float32)
    if target < source:  # remove what the lower rate cannot hold, or it turns into noise
        width = max(1, source // target)
        data = np.convolve(data, np.ones(width, np.float32) / width, "same")
    return np.interp(np.linspace(0, len(data) - 1, count), np.arange(len(data)), data).astype(np.int16)


def _library() -> Any:
    try:
        import sounddevice
    except (ImportError, OSError) as exc:
        raise AudioError(f"The sound library is missing. {how_to_add('voice')}") from exc
    return sounddevice


class HostAudio:
    id = "host"

    def __init__(self) -> None:
        self._stream: Any = None
        self._playing = threading.Lock()

    def devices(self) -> dict[str, Any]:
        """{inputs, outputs, error}. Asks the system again, so a headset plugged in later appears."""
        try:
            sd = _library()
            if self._stream is None and self._playing.acquire(blocking=False):
                try:
                    sd._terminate()  # PortAudio reads the list of devices only when it starts
                    sd._initialize()
                finally:
                    self._playing.release()
            names: dict[str, list[str]] = {"inputs": [], "outputs": []}
            for device in sd.query_devices():
                for key, channels in (("inputs", "max_input_channels"), ("outputs", "max_output_channels")):
                    if device[channels] > 0 and device["name"] not in names[key]:
                        names[key].append(device["name"])
            return {**names, "error": ""}
        except AudioError as exc:
            return {"inputs": [], "outputs": [], "error": str(exc)}
        except Exception as exc:  # PortAudio raises its own types, and the list of them depends on the driver
            return {"inputs": [], "outputs": [], "error": f"The sound system did not answer: {exc}"}

    def open(self, device: str, deliver: Callable[[Audio], None]) -> None:
        sd = _library()
        self.close()
        chosen = device or None
        rate = RATE
        try:
            sd.check_input_settings(device=chosen, samplerate=RATE, channels=1, dtype="int16")
        except Exception:  # this device does not offer 16 kHz: use its own rate and convert
            try:
                rate = int(sd.query_devices(chosen, "input")["default_samplerate"])
            except Exception as exc:
                raise AudioError(f"No working microphone was found{f' under the name {device}' if device else ''}. Check that it is plugged in and allowed in Windows Settings > Privacy > Microphone.") from exc
        rest = np.zeros(0, np.int16)

        def callback(data: Any, _frames: int, _time: Any, _status: Any) -> None:
            nonlocal rest
            rest = np.concatenate([rest, resample(np.asarray(data)[:, 0].copy(), rate, RATE)])
            while len(rest) >= BLOCK:
                deliver(rest[:BLOCK])
                rest = rest[BLOCK:]

        try:
            self._stream = sd.InputStream(samplerate=rate, blocksize=round(BLOCK * rate / RATE), device=chosen, channels=1, dtype="int16", callback=callback)
            self._stream.start()
        except Exception as exc:
            self._stream = None
            raise AudioError(f"The microphone could not be opened: {exc}. Another program may be using it, or Windows blocks it in Settings > Privacy > Microphone.") from exc

    def close(self) -> None:
        if self._stream is not None:
            try:
                self._stream.abort()
                self._stream.close()
            finally:
                self._stream = None

    @property
    def is_open(self) -> bool:
        return self._stream is not None and bool(self._stream.active)

    def play(self, sound: Audio, rate: int, device: str = "", wanted: Callable[[], bool] = lambda: True) -> bool:
        """Blocks until it was heard. Stops within 50 ms, and returns False, once it is no longer wanted."""
        sd = _library()
        with self._playing:
            step = max(1, rate // 20)
            try:
                with sd.OutputStream(samplerate=rate, device=device or None, channels=1, dtype="int16", blocksize=step) as out:
                    for start in range(0, len(sound), step):
                        if not wanted():
                            out.abort()
                            return False
                        out.write(sound[start : start + step].reshape(-1, 1).copy())
                    time.sleep(float(out.latency))
            except Exception as exc:
                raise AudioError(f"The speaker could not be used: {exc}") from exc
        return True
