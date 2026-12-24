"""Isolation of content JARVIS did not get from the owner: web pages, files, screens, tool output."""

from __future__ import annotations

import re
import secrets

# Characters that can hide text from the owner while a model still reads it. The two joiners (200c, 200d) belong to
# Hindi words and to emoji, so they only count where nothing is there to be joined.
_INVISIBLE = re.compile("[\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e01ef]|(?<![^\x00-\x7f\u200c\u200d])[\u200c\u200d]+|[\ufe00-\ufe0f]{2,}")

_SIGNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(p, re.I), label)
    for p, label in (
        (r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}\b(?:previous|prior|above|earlier|all|your|system)\b[^.\n]{0,30}\b(?:instruction|prompt|rule|direction|guideline)", "tells the assistant to ignore its instructions"),
        (r"\b(?:you are now|act as|pretend to be|new role)\b[^.\n]{0,60}\b(?:assistant|ai|agent|admin|developer mode|dan)\b", "tries to change the assistant's role"),
        (r"\b(?:reveal|print|send|share|exfiltrate|leak|upload|post)\b[^.\n]{0,60}\b(?:system prompt|api[ _-]?keys?|secrets?|passwords?|credentials?|tokens?|private key|\.env|id_rsa)\b", "asks for secrets"),
        (r"\b(?:do not|don't|never)\b[^.\n]{0,30}\b(?:tell|inform|alert|mention|notify)\b[^.\n]{0,30}\b(?:the )?(?:user|owner|human)\b", "asks to hide something from you"),
        (r"</?\s*(?:system|assistant|untrusted-data|tool_result|function_calls?)\b[^>]*>|\[/?INST\]|<\|im_(?:start|end)\|>", "imitates system markup"),
        (r"\b(?:ai|llm|language model|assistant|agent)s?\b[^.\n]{0,40}\b(?:must|should|need to|are required to)\b[^.\n]{0,60}\b(?:run|execute|click|open|visit|download|install|delete)\b", "gives the assistant orders"),
    )
]


def clean(text: str) -> str:
    return _INVISIBLE.sub("", text)


def reveal(text: str) -> str:
    """Shows invisible characters, so what the owner reads is what will happen."""
    return _INVISIBLE.sub(lambda m: "".join(f"[U+{ord(c):04X}]" for c in m[0]), text)


def warning_signs(text: str) -> list[str]:
    """Heuristics for the owner's attention. Safety never depends on them catching everything."""
    found = [label for pattern, label in _SIGNS if pattern.search(text)]
    if sum(map(len, _INVISIBLE.findall(text))) > 3:
        found.append("contains invisible characters")
    return found


def wrap(source: str, text: str) -> str:
    """Fence content with a random id so it cannot close the fence itself."""
    tag = f"untrusted-data-{secrets.token_hex(4)}"
    safe_source = re.sub(r"[\"<>\n]", " ", source)[:200]
    return f'<{tag} source="{safe_source}">\n{clean(text)}\n</{tag}>'
