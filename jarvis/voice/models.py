"""Speech model files: which are needed, which are installed, and downloading them."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import shutil
import time
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from ..config.paths import data_file
from ..core.db import new_id
from ..core.download import DownloadError, fetch
from ..core.extras import how_to_add

if TYPE_CHECKING:
    from ..runtime import Jarvis

_WHISPER_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt", "vocabulary.json", "preprocessor_config.json")


@lru_cache(maxsize=1)
def catalog() -> dict[str, Any]:
    return json.loads(data_file("voices.json").read_text(encoding="utf-8"))


def has(package: str) -> bool:
    return importlib.util.find_spec(package) is not None


class SpeechModels:
    def __init__(self, app: Jarvis) -> None:
        self._app = app
        self.folder = app.paths.models / "speech"
        self.jobs: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    # -- where things are ---------------------------------------------------------------------
    def wake_file(self, name: str) -> Path | None:
        path = self.folder / "wake" / f"{Path(name).name}.onnx"
        shared = [self.folder / "wake" / f for f in catalog()["wake"]["shared"]]
        return path if path.is_file() and all(p.is_file() for p in shared) else None

    def vad_file(self) -> Path | None:
        path = self.folder / "wake" / "silero_vad.onnx"
        return path if path.is_file() else None

    def stt_folder(self, size: str) -> Path | None:
        path = self.folder / "stt" / Path(size).name
        return path if (path / "model.bin").is_file() and (path / "config.json").is_file() else None

    def voice_file(self, voice: str) -> Path | None:
        path = self.folder / "tts" / f"{Path(voice).name}.onnx"
        return path if path.is_file() and path.with_name(path.name + ".json").is_file() else None

    def status(self) -> dict[str, Any]:
        cat = catalog()
        return {
            "wake": {
                "license": cat["wake"]["license"], "size": cat["wake"]["size"], "runtime": has("onnxruntime"),
                "models": [{"id": k, "phrase": v, "installed": self.wake_file(k) is not None} for k, v in cat["wake"]["models"].items()],
            },
            "stt": {"license": cat["stt"]["license"], "runtime": has("faster_whisper"), "sizes": [{**s, "installed": self.stt_folder(s["id"]) is not None} for s in cat["stt"]["sizes"]]},
            "tts": {"license": cat["tts"]["license"], "runtime": has("piper"), "voices": [{**{k: v.get(k, "") for k in ("id", "language", "label", "size", "license")}, "installed": self.voice_file(v["id"]) is not None} for v in cat["tts"]["voices"]]},
            "jobs": list(self.jobs.values()), "how": {"voice": how_to_add("voice"), "piper": how_to_add("piper")},
        }  # fmt: skip

    # -- downloads ----------------------------------------------------------------------------
    def download(self, kind: str, item: str) -> str:
        """Starts in the background; progress arrives as `voice.download` events."""
        known = {"wake": catalog()["wake"]["models"], "stt": [s["id"] for s in catalog()["stt"]["sizes"]], "tts": [v["id"] for v in catalog()["tts"]["voices"]]}
        if item not in known.get(kind, ()):
            raise ValueError(f"There is no speech model '{item}'.")
        for job in self.jobs.values():
            if job["status"] == "running" and (job["kind"], job["item"]) == (kind, item):
                return job["id"]
        job = {"id": new_id("dl"), "kind": kind, "item": item, "status": "running", "done": 0, "total": 0, "error": ""}
        self.jobs[job["id"]] = job
        self._tasks[job["id"]] = self._app.spawn(self._run(job), f"download {item}")
        return job["id"]

    def cancel(self, job_id: str) -> None:
        if (task := self._tasks.get(job_id)) and not task.done():
            task.cancel()

    async def _run(self, job: dict[str, Any]) -> None:
        bus, last = self._app.bus, 0.0

        def progress(done: int, total: int) -> None:
            nonlocal last
            job["done"], job["total"] = done, total
            if time.monotonic() - last > 0.4:
                last = time.monotonic()
                bus.publish("voice.download", **job)

        try:
            await {"wake": self._wake, "stt": self._stt, "tts": self._tts}[job["kind"]](job["item"], progress)
            job["status"] = "done"
            self._app.audit.log("model", "speech model downloaded", target=job["item"], status="ok")
        except asyncio.CancelledError:
            job["status"], job["error"] = "cancelled", "Stopped. Start it again to continue."
        except (DownloadError, httpx.HTTPError, OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
            job["status"], job["error"] = "failed", str(exc) or type(exc).__name__
        finally:
            self._tasks.pop(job["id"], None)
            bus.publish("voice.download", **job)
        if job["status"] == "done":
            await self._app.voice.models_changed()

    async def _wake(self, _item: str, progress: Any) -> None:
        source = catalog()["wake"]
        archive = await fetch(source["url"], self.folder / "wake" / "package.zip", sha256=source["sha256"], size=source["size"], progress=progress)
        wanted = {f"{m}.onnx" for m in source["models"]} | set(source["shared"])

        def unpack() -> None:
            with zipfile.ZipFile(archive) as package:
                for name in package.namelist():
                    if (base := name.rsplit("/", 1)[-1]) in wanted:
                        (archive.parent / base).write_bytes(package.read(name))
            archive.unlink()

        await asyncio.to_thread(unpack)

    async def _stt(self, size: str, progress: Any) -> None:
        repo = catalog()["stt"]["repo"].format(size=size)
        async with httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(30, read=60)) as client:
            listing = await client.get(f"https://huggingface.co/api/models/{repo}/tree/main")
            listing.raise_for_status()
            files = [f for f in listing.json() if f["path"] in _WHISPER_FILES]
            total, finished = sum(f["size"] for f in files), 0
            folder = self.folder / "stt" / size
            for file in sorted(files, key=lambda f: f["path"] == "model.bin"):  # the large one last, so a half download is never taken for a model
                target = folder / file["path"]
                if not (target.is_file() and target.stat().st_size == file["size"]):
                    base = finished
                    await fetch(
                        f"https://huggingface.co/{repo}/resolve/main/{file['path']}", target, sha256=(file.get("lfs") or {}).get("oid", ""), size=file["size"],
                        progress=lambda done, _t, base=base: progress(base + done, total), client=client,
                    )  # fmt: skip
                finished += file["size"]

    async def _tts(self, voice: str, progress: Any) -> None:
        entry = next(v for v in catalog()["tts"]["voices"] if v["id"] == voice)
        target = self.folder / "tts" / f"{voice}.onnx"
        await fetch(entry["url"] + ".json", target.with_name(target.name + ".json"))
        await fetch(entry["url"], target, sha256=entry["sha256"], size=entry["size"], progress=progress)

    def remove(self, kind: str, item: str) -> bool:
        path = {"wake": self.wake_file, "stt": self.stt_folder, "tts": self.voice_file}[kind](item)
        if path is None:
            return False
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        return True
