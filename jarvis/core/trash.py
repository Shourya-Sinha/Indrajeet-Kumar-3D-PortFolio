"""Deleting so that it can be taken back.

Where Windows has no Recycle Bin, such as on a USB stick, it deletes for good when a program asks for the bin, and
says nothing. So JARVIS looks first, and looks into the bin afterwards.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any

_BIN = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume"
_POLICY = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"


def final_because(path: Path, size: int) -> str:
    """Why deleting this could not be undone. Empty when it goes to the Recycle Bin."""
    if sys.platform != "win32":
        return ""
    import ctypes
    import winreg

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    drive = _drive(path)
    if not drive or kernel32.GetDriveTypeW(drive) != 3:  # 3: a built-in disk
        return f"The drive {drive or path.anchor} has no Recycle Bin"
    name = ctypes.create_unicode_buffer(80)
    volume = name.value.partition("Volume")[2].strip("\\") if kernel32.GetVolumeNameForVolumeMountPointW(drive, name, 80) else ""
    if _setting(winreg.HKEY_CURRENT_USER, rf"{_BIN}\{volume}", "NukeOnDelete") or any(_setting(hive, _POLICY, "NoRecycleFiles") for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)):
        return f"The Recycle Bin is switched off for the drive {drive}"
    room = _setting(winreg.HKEY_CURRENT_USER, rf"{_BIN}\{volume}", "MaxCapacity")
    if size > (room * 1024 * 1024 if room else shutil.disk_usage(drive).total * 0.05):
        return f"This is larger than the Recycle Bin of the drive {drive}"
    return ""


def discard(path: Path) -> bool:
    """Moves a file or folder to the Recycle Bin. False when it is gone but did not arrive there."""
    from send2trash import send2trash

    drive = _drive(path) if sys.platform == "win32" else ""
    before = _count(drive)
    send2trash(str(path))
    after = _count(drive)
    return before is None or after is None or after > before


def size_of(path: Path) -> int:
    from ..security.paths import walk

    if path.is_file():
        return path.stat().st_size
    total = 0
    for base, _folders, files in walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
            except OSError:
                continue
    return total


def _drive(path: Path) -> str:
    import ctypes

    found = ctypes.create_unicode_buffer(1024)
    return found.value if ctypes.WinDLL("kernel32").GetVolumePathNameW(str(path), found, 1024) else ""  # type: ignore[attr-defined]


def _setting(hive: Any, place: str, name: str) -> int:
    import winreg

    try:
        with winreg.OpenKey(hive, place) as key:  # type: ignore[attr-defined]
            value = winreg.QueryValueEx(key, name)[0]  # type: ignore[attr-defined]
    except OSError:
        return 0
    return value if isinstance(value, int) else 0


def _count(drive: str) -> int | None:
    """How many things lie in the Recycle Bin of a drive. None when that cannot be told."""
    if not drive:
        return None
    import ctypes

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint32), ("i64Size", ctypes.c_int64), ("i64NumItems", ctypes.c_int64)]

    info = Info(ctypes.sizeof(Info))
    return info.i64NumItems if ctypes.WinDLL("shell32").SHQueryRecycleBinW(drive, ctypes.byref(info)) == 0 else None  # type: ignore[attr-defined]
