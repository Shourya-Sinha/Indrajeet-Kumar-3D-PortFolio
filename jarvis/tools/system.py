"""System tools: status, processes, volume, brightness, lock, power."""

from __future__ import annotations

import asyncio
import os
import sys
import time
from typing import TYPE_CHECKING, Literal

import psutil
from pydantic import Field

from ..desktop import winsys
from ..security.levels import EXEC, Assessment, Level
from .base import NoParams, Params, Tool, ToolContext, ToolError, ToolResult

if TYPE_CHECKING:
    from ..runtime import Jarvis

PROTECTED = {
    "system", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "lsaiso.exe", "svchost.exe",
    "dwm.exe", "msmpeng.exe", "nissrv.exe", "mpdefendercoreservice.exe", "securityhealthservice.exe", "fontdrvhost.exe", "sihost.exe",
    "systemd", "init", "kthreadd", "dbus-daemon", "sshd",
}  # fmt: skip


class StatusParams(Params):
    only: Literal["all", "battery"] = "all"


class ProcessListParams(Params):
    sort: Literal["cpu", "memory"] = "cpu"
    limit: int = Field(12, ge=1, le=100)
    name: str = Field("", description="Only processes whose name contains this")


class ProcessStopParams(Params):
    pid: int = Field(description="Process ID from process_list", ge=1)


class VolumeParams(Params):
    action: Literal["get", "set", "up", "down", "mute", "unmute"] = "get"
    level: int | None = Field(None, ge=0, le=100, description="Percent, for 'set'")
    step: int = Field(10, ge=1, le=50)


class BrightnessParams(Params):
    level: int | None = Field(None, ge=0, le=100, description="Percent; empty reads the current value")


class PowerParams(Params):
    action: Literal["shutdown", "restart", "sleep", "hibernate", "sign_out", "cancel"]
    delay_s: int = Field(30, ge=10, le=3600, description="Seconds before a shutdown or restart, so it can be cancelled")


def _windows(_app: Jarvis) -> tuple[bool, str]:
    return (True, "") if sys.platform == "win32" else (False, "This works on Windows only.")


def _battery(s: dict) -> ToolResult:
    if "battery" not in s:
        raise ToolError("This computer has no battery.")
    level, plugged = s["battery"], s["charging"]
    say = {"hinglish": f"Battery {level}% hai, {'charge ho rahi hai' if plugged else 'charger nahi laga hai'}.", "hi": f"बैटरी {level}% है, {'चार्ज हो रही है' if plugged else 'चार्जर नहीं लगा है'}।"}
    return ToolResult(f"The battery is at {level}%, {'charging' if plugged else 'not charging'}", data={"battery": level, "charging": plugged, "say": say})


async def system_status(p: StatusParams, ctx: ToolContext) -> ToolResult:
    if p.only == "battery":
        return _battery(await asyncio.to_thread(ctx.app.monitor.sample))
    ctx.app.monitor.sample()
    await asyncio.sleep(0.4)  # CPU and network need two readings
    s = await asyncio.to_thread(ctx.app.monitor.sample)
    h = ctx.app.hardware
    lines = [
        f"CPU: {s['cpu']:.0f}% ({h.get('cpu') or 'unknown'}, {h.get('threads')} threads)",
        f"Memory: {s['ram']:.0f}% used, {s['ram_free_mb'] / 1024:.1f} of {s['ram_total_mb'] / 1024:.1f} GB free",
        f"Disk: {s['disk']:.0f}% used, {s['disk_free_gb']:.0f} GB free",
        f"Network: {s.get('net_down', 0) / 1024:.0f} KB/s down, {s.get('net_up', 0) / 1024:.0f} KB/s up",
        f"Processes: {s['processes']}, up {s['uptime_s'] // 3600} h {s['uptime_s'] % 3600 // 60} min",
    ]
    if "gpu" in s:
        lines.append(f"GPU: {s['gpu']}% ({h['gpus'][0]['name']}), {s['vram_used_mb']:.0f} of {s['vram_total_mb']:.0f} MB in use")
    if "battery" in s:
        lines.append(f"Battery: {s['battery']}% ({'charging' if s['charging'] else 'on battery'})")
    short = f"CPU {s['cpu']:.0f}%, memory {s['ram']:.0f}%, disk {s['disk']:.0f}%" + (f", battery {s['battery']}%" if "battery" in s else "")
    return ToolResult(short, "\n".join(lines), s)


async def process_list(p: ProcessListParams, ctx: ToolContext) -> ToolResult:
    def snapshot() -> list[dict]:
        procs = [q for q in psutil.process_iter(["pid", "name", "memory_info", "username"]) if p.name.lower() in (q.info["name"] or "").lower()]
        for q in procs:
            try:
                q.cpu_percent()
            except psutil.Error:
                continue
        time.sleep(0.4)
        rows = []
        for q in procs:
            try:
                memory = q.info["memory_info"]
                rows.append({"pid": q.pid, "name": q.info["name"], "cpu": round(q.cpu_percent() / (psutil.cpu_count() or 1), 1), "memory_mb": round(memory.rss / 1048576) if memory else 0})
            except psutil.Error:
                continue
        return sorted(rows, key=lambda r: r["cpu" if p.sort == "cpu" else "memory_mb"], reverse=True)[: p.limit]

    rows = await asyncio.to_thread(snapshot)
    text = "\n".join(f"{r['pid']:>7}  {r['cpu']:>5}% CPU  {r['memory_mb']:>6} MB  {r['name']}" for r in rows)
    top = f"{rows[0]['name']} uses the most" if rows else "No matching processes"
    return ToolResult(f"Listed {len(rows)} processes. {top}.", text or "No matching processes", {"processes": rows})


def _target(pid: int) -> psutil.Process:
    try:
        proc = psutil.Process(pid)
        name = proc.name()
    except psutil.Error as exc:
        raise ToolError(f"There is no process {pid} any more.") from exc
    mine = {os.getpid(), *(p.pid for p in psutil.Process().parents())}
    if name.lower() in PROTECTED or pid in mine or pid <= 4:
        raise ToolError(f"{name} is needed by the system or by JARVIS and cannot be stopped.")
    return proc


def _assess_stop(p: ProcessStopParams, ctx: ToolContext) -> Assessment:
    proc = _target(p.pid)
    return Assessment(Level.ELEVATED, f"Force {proc.name()} to stop", f"{proc.name()} (process {p.pid})", detail={"warning": "Unsaved work in it is lost."}, ask="unsaved work can be lost")


async def process_stop(p: ProcessStopParams, ctx: ToolContext) -> ToolResult:
    proc = _target(p.pid)
    name = proc.name()

    def stop() -> bool:
        proc.terminate()
        try:
            proc.wait(5)
        except psutil.TimeoutExpired:
            proc.kill()
            proc.wait(5)
        return not proc.is_running()

    try:
        gone = await asyncio.to_thread(stop)
    except psutil.AccessDenied as exc:
        raise ToolError(f"Windows does not allow JARVIS to stop {name}. It may run as administrator.") from exc
    return ToolResult(f"Stopped {name}" if gone else f"{name} did not stop", ok=gone)


async def volume(p: VolumeParams, ctx: ToolContext) -> ToolResult:
    if p.action == "set" and p.level is None:
        raise ToolError("Say which level to set, from 0 to 100.")
    kwargs = {
        "get": None, "set": {"level": p.level}, "up": {"change": p.step}, "down": {"change": -p.step}, "mute": {"muted": True}, "unmute": {"muted": False},
    }[p.action]  # fmt: skip
    state = await asyncio.to_thread(winsys.get_volume) if kwargs is None else await asyncio.to_thread(lambda: winsys.set_volume(**kwargs))
    return ToolResult(f"Volume is {state['level']}%" + (" and muted" if state["muted"] else ""), data=state)


async def brightness(p: BrightnessParams, ctx: ToolContext) -> ToolResult:
    level = await asyncio.to_thread(winsys.get_brightness if p.level is None else lambda: winsys.set_brightness(p.level or 0))
    return ToolResult(f"Brightness is {level}%", data={"level": level})


async def screen_lock(_p: NoParams, ctx: ToolContext) -> ToolResult:
    await asyncio.to_thread(winsys.lock)
    return ToolResult("Locked the screen")


def _assess_power(p: PowerParams, ctx: ToolContext) -> Assessment:
    if p.action == "cancel":
        return Assessment(Level.NORMAL, "Cancel the planned shutdown", ctx.app.hardware.get("computer", ""))
    words = {"shutdown": "Shut down", "restart": "Restart", "sleep": "Put to sleep", "hibernate": "Hibernate", "sign_out": "Sign out of"}
    level = Level.CRITICAL if p.action in ("shutdown", "restart", "sign_out") else Level.ELEVATED
    wait = f" in {p.delay_s} s" if p.action in ("shutdown", "restart") else ""
    return Assessment(level, f"{words[p.action]} this computer{wait}", ctx.app.hardware.get("computer", ""), effects=frozenset({EXEC}), confirm_phrase=p.action.replace("_", " "), detail={"warning": "Unsaved work can be lost."})


async def power(p: PowerParams, ctx: ToolContext) -> ToolResult:
    await asyncio.to_thread(winsys.power, p.action, p.delay_s)
    text = {"cancel": "Cancelled the planned shutdown", "sleep": "Going to sleep", "hibernate": "Hibernating", "sign_out": "Signing out"}.get(
        p.action, f"The computer will {'shut down' if p.action == 'shutdown' else 'restart'} in {p.delay_s} seconds. Say 'cancel shutdown' to stop it."
    )
    return ToolResult(text)


def tools() -> list[Tool]:
    api = {"category": "system", "method": "Windows API", "available": _windows}
    return [
        Tool("system_status", "System status", "Current CPU, memory, disk, network, GPU and battery readings.", StatusParams, Level.READ, system_status, "system", "in process"),
        Tool("process_list", "List processes", "Running processes sorted by CPU or memory.", ProcessListParams, Level.READ, process_list, "system", "in process"),
        Tool("process_stop", "Stop a process", "Force one process to stop by its ID.", ProcessStopParams, Level.ELEVATED, process_stop, "system", "in process", _assess_stop),
        Tool("volume", "Volume", "Read or change the speaker volume.", VolumeParams, Level.NORMAL, volume, **api),
        Tool("brightness", "Brightness", "Read or change the screen brightness.", BrightnessParams, Level.NORMAL, brightness, **api),
        Tool("screen_lock", "Lock the screen", "Lock Windows.", NoParams, Level.NORMAL, screen_lock, **api),
        Tool("power", "Power", "Shut down, restart, sleep, hibernate, sign out, or cancel a planned shutdown.", PowerParams, Level.CRITICAL, power, assess=_assess_power, **api),
    ]  # fmt: skip
