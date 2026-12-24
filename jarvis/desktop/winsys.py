"""Volume, brightness, lock and power through Windows itself."""

from __future__ import annotations

import subprocess
import sys

from ..core.process import ProcessRunner, clean_env
from ..tools.base import ToolError

IS_WINDOWS = sys.platform == "win32"
NO_SPEAKER = "Windows reports no audio output device. Connect speakers or headphones and try again."


def get_volume() -> dict[str, float | bool]:
    endpoint = _endpoint()
    return {"level": round(endpoint.GetMasterVolumeLevelScalar() * 100), "muted": bool(endpoint.GetMute())}


def _endpoint():
    import comtypes
    from pycaw.pycaw import AudioUtilities

    try:
        comtypes.CoInitialize()
    except OSError:
        pass  # this worker thread already has COM, in the other mode; that works too
    try:
        device = AudioUtilities.GetSpeakers()
        if device is None:
            raise ToolError(NO_SPEAKER)
        return device.EndpointVolume
    except comtypes.COMError as exc:
        raise ToolError(NO_SPEAKER) from exc


def set_volume(level: int | None = None, muted: bool | None = None, change: int | None = None) -> dict[str, float | bool]:
    endpoint = _endpoint()
    if change is not None:
        level = max(0, min(100, round(endpoint.GetMasterVolumeLevelScalar() * 100) + change))
    if level is not None:
        endpoint.SetMasterVolumeLevelScalar(level / 100, None)
        if level > 0 and muted is None:
            endpoint.SetMute(0, None)
    if muted is not None:
        endpoint.SetMute(int(muted), None)
    return get_volume()


def _powershell(script: str) -> str:
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=15, check=False,
        stdin=subprocess.DEVNULL, creationflags=0x08000000 if IS_WINDOWS else 0,
    )  # fmt: skip
    if done.returncode != 0:
        raise ToolError((done.stderr or done.stdout).strip().splitlines()[0][:300] if (done.stderr or done.stdout).strip() else "Windows refused the request.")
    return done.stdout.strip()


def get_brightness() -> int:
    out = _powershell("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | Select-Object -First 1).CurrentBrightness")
    if not out.isdigit():
        raise ToolError("This display does not support brightness control through Windows.")
    return int(out)


def set_brightness(level: int) -> int:
    get_brightness()
    _powershell(
        "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | Select-Object -First 1; "
        f"Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness=[byte]{int(level)}}} | Out-Null"
    )
    return get_brightness()


def lock() -> None:
    import ctypes

    if not ctypes.windll.user32.LockWorkStation():
        raise ToolError("Windows refused to lock the screen.")


def power_argv(action: str, delay_s: int) -> list[str]:
    """Shut down and restart use a delay, so the owner can still cancel."""
    return {
        "shutdown": ["shutdown", "/s", "/t", str(delay_s), "/c", "JARVIS: you asked for a shutdown"],
        "restart": ["shutdown", "/r", "/t", str(delay_s), "/c", "JARVIS: you asked for a restart"],
        "sign_out": ["shutdown", "/l"],
        "hibernate": ["shutdown", "/h"],
        "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
        "cancel": ["shutdown", "/a"],
    }[action]


def power(action: str, delay_s: int) -> None:
    done = subprocess.run(power_argv(action, delay_s), capture_output=True, text=True, timeout=15, check=False, creationflags=0x08000000 if IS_WINDOWS else 0)
    if done.returncode != 0:
        raise ToolError((done.stderr or done.stdout).strip()[:300] or f"Windows refused to {action}.")


_TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$key = 'HKCU:\Software\Classes\AppUserModelId\JARVIS.Assistant'
if (-not (Test-Path $key)) { New-Item $key -Force | Out-Null; New-ItemProperty $key -Name DisplayName -Value 'JARVIS' -PropertyType String -Force | Out-Null }
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast><visual><binding template="ToastGeneric"><text></text><text></text></binding></visual></toast>')
$lines = $xml.GetElementsByTagName('text')
[void]$lines.Item(0).AppendChild($xml.CreateTextNode($env:JARVIS_TITLE))
[void]$lines.Item(1).AppendChild($xml.CreateTextNode($env:JARVIS_TEXT))
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('JARVIS.Assistant').Show((New-Object Windows.UI.Notifications.ToastNotification $xml))
"""


async def toast(processes: ProcessRunner, title: str, text: str) -> str:
    """Shows a Windows notification. Returns the problem, or nothing. The text travels as data, never as code."""
    env = clean_env(extra={"JARVIS_TITLE": title[:120], "JARVIS_TEXT": text[:400]})
    done = await processes.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "& ([scriptblock]::Create([Console]::In.ReadToEnd()))"], timeout=20, env=env, stdin=_TOAST.encode())
    return "" if done.exit_code == 0 else " ".join(done.output.split())[:300] or f"exit code {done.exit_code}"
