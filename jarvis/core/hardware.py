"""What this computer has, detected at runtime. Unknown values stay unknown."""

from __future__ import annotations

import asyncio
import os
import platform
import shutil
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Any

import psutil

if TYPE_CHECKING:
    from ..runtime import Jarvis

_NO_WINDOW = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


def _run(argv: list[str], timeout: float = 5) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False, stdin=subprocess.DEVNULL, **_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def nvidia() -> list[dict[str, Any]]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    out = _run([exe, "--query-gpu=name,memory.total,memory.used,utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"])
    gpus = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 5:
            number = [float(p) if p.replace(".", "", 1).isdigit() else None for p in parts[1:]]
            gpus.append({"name": parts[0], "vram_total_mb": number[0], "vram_used_mb": number[1], "load": number[2], "temp_c": number[3]})
    return gpus


def display_adapters() -> list[str]:
    if sys.platform != "win32":
        return []
    out = _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController).Name"], 10)
    return [line.strip() for line in out.splitlines() if line.strip()]


def detect() -> dict[str, Any]:
    gpus = nvidia()
    cpu = platform.processor()
    if sys.platform == "linux":
        try:
            with open("/proc/cpuinfo", encoding="utf-8") as fh:
                cpu = next((line.split(":", 1)[1].strip() for line in fh if line.startswith("model name")), cpu)
        except OSError:
            pass
    elif sys.platform == "win32":
        cpu = _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"], 10).strip() or cpu
    return {
        "os": f"{platform.system()} {platform.release()}",
        "platform": sys.platform,
        "computer": platform.node(),
        "cpu": cpu,
        "cores": psutil.cpu_count(logical=False),
        "threads": psutil.cpu_count(),
        "ram_mb": round(psutil.virtual_memory().total / 1048576),
        "gpus": gpus,
        "adapters": [g["name"] for g in gpus] or display_adapters(),
        "cuda": bool(gpus),
    }


class BatteryWatch:
    """Says once when the battery gets low, once more when it gets very low, and once when it is full."""

    LOW = (20, 10, 5)

    def __init__(self) -> None:
        self._told: set[int] = set()

    def check(self, percent: float, plugged: bool | None) -> tuple[str, str] | None:
        if plugged:
            low = [x for x in self._told if x != 100]
            self._told -= set(low)
            if percent >= 100 and 100 not in self._told:
                self._told.add(100)
                return "Battery full", "The battery is full. You can unplug the charger."
            return None
        if percent < 95:
            self._told.discard(100)
        due = [x for x in self.LOW if percent <= x and x not in self._told]
        if not due:
            return None
        self._told.update(due)
        return "Battery low", f"The battery is at {percent:.0f}%. " + ("Save your work and plug in the charger now." if percent <= 10 else "Please plug in the charger.")


class SystemMonitor:
    """Samples load while someone is watching. Every value comes from the operating system."""

    def __init__(self, app: Jarvis, interval: float = 2.0) -> None:
        self._app = app
        self.interval = interval
        self.watchers = 0
        self.last: dict[str, Any] = {}
        self._net: tuple[float, int, int] | None = None
        self._disk = os.path.abspath(os.sep) if sys.platform != "win32" else os.environ.get("SystemDrive", "C:") + "\\"
        psutil.cpu_percent()

    def sample(self) -> dict[str, Any]:
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(self._disk)
        out: dict[str, Any] = {
            "ts": time.time(), "cpu": psutil.cpu_percent(), "ram": memory.percent, "ram_used_mb": round((memory.total - memory.available) / 1048576),
            "ram_total_mb": round(memory.total / 1048576), "ram_free_mb": round(memory.available / 1048576), "disk": disk.percent,
            "disk_free_gb": round(disk.free / 1e9, 1), "disk_total_gb": round(disk.total / 1e9, 1), "processes": len(psutil.pids()),
            "uptime_s": round(time.time() - psutil.boot_time()),
        }  # fmt: skip
        counters = psutil.net_io_counters()
        now = time.monotonic()
        if counters:
            if self._net:
                span = max(now - self._net[0], 0.001)
                out["net_down"] = round((counters.bytes_recv - self._net[1]) / span)
                out["net_up"] = round((counters.bytes_sent - self._net[2]) / span)
            self._net = (now, counters.bytes_recv, counters.bytes_sent)
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        if battery:
            out["battery"] = round(battery.percent)
            out["charging"] = battery.power_plugged
        if gpus := (nvidia() if self._app.hardware.get("cuda") else []):
            out["gpu"], out["vram_used_mb"], out["vram_total_mb"], out["gpu_temp"] = gpus[0]["load"], gpus[0]["vram_used_mb"], gpus[0]["vram_total_mb"], gpus[0]["temp_c"]
        me = psutil.Process()
        out["jarvis_cpu"], out["jarvis_ram_mb"] = me.cpu_percent(), round(me.memory_info().rss / 1048576)
        self.last = out
        return out

    async def run(self) -> None:
        lagged = 0
        battery, looked = BatteryWatch(), 0.0
        while True:
            before = time.perf_counter()
            await asyncio.sleep(self.interval)
            lag = (time.perf_counter() - before - self.interval) * 1000
            lagged += 1
            if lag > 50 or lagged % 30 == 0:
                self._app.metrics.record("loop.lag_ms", max(lag, 0))
            if time.monotonic() - looked > 60 and self._app.settings.current.desktop.battery_alerts and hasattr(psutil, "sensors_battery"):
                looked = time.monotonic()
                state = await asyncio.to_thread(psutil.sensors_battery)
                if state and (note := battery.check(state.percent, state.power_plugged)):
                    self._app.notify(*note)
            if self.watchers > 0:
                try:
                    self._app.bus.publish("metrics.sample", **await asyncio.to_thread(self.sample))
                except psutil.Error:
                    continue
