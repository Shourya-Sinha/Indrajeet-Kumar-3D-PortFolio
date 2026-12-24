"""How the owner adds an optional part of JARVIS. Said in one place, so every page gives the same, working advice.

Never a "pip install jarvis-..." line: JARVIS is not on the public package index, so whoever registered that name there
would have their code run by everyone who follows the advice.
"""

from __future__ import annotations

import sys


def how_to_add(extra: str) -> str:
    command = f"powershell -ExecutionPolicy Bypass -File install.ps1 -Extras {extra}" if sys.platform == "win32" else f"./install.sh {extra}"
    return f"In the folder you installed JARVIS from, run: {command}"
