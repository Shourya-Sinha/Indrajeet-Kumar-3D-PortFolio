"""Times in everyday words, in English, Hinglish and Hindi: "tomorrow at 5 pm", "10 minute baad", "हर दिन सुबह 8 बजे"."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

_NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60, "ninety": 90,
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "che": 6, "chhe": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11, "barah": 12, "pandrah": 15, "bees": 20, "tees": 30, "chalis": 40, "pachas": 50, "saath": 60,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12, "पंद्रह": 15, "बीस": 20, "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60,
}  # fmt: skip
_HALF = {"half an": 0.5, "half a": 0.5, "aadhe": 0.5, "adhe": 0.5, "aadha": 0.5, "आधे": 0.5, "आधा": 0.5, "dedh": 1.5, "डेढ़": 1.5, "one and a half": 1.5, "a couple of": 2, "a few": 3}
_AMOUNT = r"(\d{1,4}(?:\.\d+)?|" + "|".join(sorted((re.escape(k) for k in (*_NUMBERS, *_HALF)), key=len, reverse=True)) + ")"
_UNITS = {
    r"(?:seconds?|secs?|sec|सेकंड|सेकेंड)": 1 / 60, r"(?:minutes?|mins?|minat|मिनट|मिनिट)": 1, r"(?:hours?|hrs?|hr|ghante|ghanta|ghantey|घंटे|घंटा|घण्टे)": 60, r"(?:days?|din|दिन)": 1440, r"(?:weeks?|hafte|hafta|हफ्ते|हफ़्ते)": 10080,
}  # fmt: skip
_UNIT = "(" + "|".join(_UNITS) + ")"
_DAYS = {
    "today": 0, "aaj": 0, "आज": 0, "tonight": 0, "tomorrow": 1, "kal": 1, "कल": 1, "day after tomorrow": 2, "parso": 2, "parson": 2, "परसों": 2,
}  # fmt: skip
_WEEK = ("monday|mon|somvar|somwar|सोमवार", "tuesday|tue|mangalvar|mangalwar|मंगलवार", "wednesday|wed|budhvar|budhwar|बुधवार", "thursday|thu|guruvar|guruwar|गुरुवार|गुरूवार", "friday|fri|shukravar|shukrawar|शुक्रवार", "saturday|sat|shanivar|shaniwar|शनिवार", "sunday|sun|ravivar|raviwar|itwar|रविवार|इतवार")
_WEEKDAY = "(?:" + "|".join(_WEEK) + ")"
_PARTS = {"morning": 0, "subah": 0, "सुबह": 0, "afternoon": 12, "dopahar": 12, "दोपहर": 12, "evening": 12, "shaam": 12, "sham": 12, "शाम": 12, "night": 12, "raat": 12, "रात": 12, "tonight": 12}
_DEFAULT = {"morning": 9, "subah": 9, "सुबह": 9, "afternoon": 14, "dopahar": 14, "दोपहर": 14, "evening": 18, "shaam": 18, "sham": 18, "शाम": 18, "night": 21, "raat": 21, "रात": 21, "tonight": 21}
_W = r"(?<![\w\u0900-\u097f])"
_E = r"(?![\w\u0900-\u097f])"

_RELATIVE = re.compile(rf"{_W}(?:(?:in|after)\s+{_AMOUNT}\s*{_UNIT}(?:\s+from now)?|{_AMOUNT}\s*{_UNIT}\s+(?:from now|baad|ke baad|mein|me|बाद|के बाद|में)){_E}", re.I)
_DURATION = re.compile(rf"{_W}{_AMOUNT}\s*{_UNIT}{_E}", re.I)
_EVERY = re.compile(rf"{_W}(?:every|each|har|हर)\s+(?:{_AMOUNT}\s*)?{_UNIT}{_E}(?!\s+(?:at|ko)\s+\d)", re.I)
_DAILY = re.compile(rf"{_W}(?:every\s*(?:day|morning|evening|night|afternoon)|daily|each day|har (?:din|roz|subah|shaam|sham|raat)|roz(?:ana)?|हर (?:दिन|रोज़|रोज|सुबह|शाम|रात)|रोज़|रोज){_E}", re.I)
_WEEKDAYS = re.compile(rf"{_W}(?:(?:on |every )?weekdays|every weekday|monday to friday|monday through friday){_E}", re.I)
_WEEKEND = re.compile(rf"{_W}(?:(?:on |every )?weekends?){_E}", re.I)
_EVERY_DAY_NAMES = re.compile(rf"{_W}(?:every|har|हर)\s+({_WEEKDAY}(?:(?:\s*,\s*|\s+and\s+|\s+aur\s+|\s+और\s+){_WEEKDAY})*){_E}", re.I)
_DATE = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?:[T\s]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?(?!\d)")
_DAY = re.compile(rf"{_W}(day after tomorrow|tomorrow|tonight|today|aaj|kal|parson?|आज|कल|परसों|(?:(?:on|this|next)\s+)?{_WEEKDAY}(?:\s+ko|\s+को)?){_E}", re.I)
_PART = re.compile(rf"{_W}(?:in the |at )?({'|'.join(sorted(_PARTS, key=len, reverse=True))}){_E}", re.I)
_CLOCK = re.compile(rf"{_W}(?:(at|by|around)\s+)?(\d{{1,2}})(?:[:.](\d{{2}}))?\s*(a\.?m\.?|p\.?m\.?|o'?clock|baje|बजे)?{_E}(?!\s*{_UNIT})(?!\s*%)", re.I)
_NOON = re.compile(rf"{_W}(?:at )?(noon|midnight){_E}", re.I)


def _amount(word: str) -> float:
    low = word.lower()
    return float(low) if re.fullmatch(r"\d+(?:\.\d+)?", low) else _HALF.get(low) or float(_NUMBERS[low])


def _minutes(amount: str, unit: str) -> float:
    return _amount(amount) * next(v for p, v in _UNITS.items() if re.fullmatch(p, unit, re.I))


def _weekday(word: str) -> int:
    return next(i for i, p in enumerate(_WEEK) if re.fullmatch(p, word, re.I))


def _clock(text: str, now: datetime) -> tuple[int, int, bool, list[tuple[int, int]]] | None:
    """(hour, minute, sure about am or pm, places in the text)."""
    if m := _NOON.search(text):
        return (12 if m[1].lower() == "noon" else 0), 0, True, [m.span()]
    part = _PART.search(text)
    for m in _CLOCK.finditer(text):
        hour, minute, mark = int(m[2]), int(m[3] or 0), (m[4] or "").lower().replace(".", "")
        if hour > 23 or minute > 59 or not (mark or m[1] or m[3] or part):
            continue  # a bare number is not a time
        spans = [m.span()] + ([part.span()] if part else [])
        if mark in ("am", "pm"):
            if not 1 <= hour <= 12:
                continue
            return hour % 12 + (12 if mark == "pm" else 0), minute, True, spans
        if part and hour <= 12:
            shift = _PARTS[part[1].lower()]
            late = part[1].lower() in ("night", "raat", "रात", "tonight") and (hour == 12 or hour < 5)
            return (hour % 12 if late or not shift else hour % 12 + 12), minute, True, spans
        return hour, minute, hour > 12 or hour == 0 or (len(m[2]) == 2 and m[2].startswith("0")), spans
    if part:
        return _DEFAULT[part[1].lower()], 0, True, [part.span()]
    return None


def _cut(text: str, spans: list[tuple[int, int]]) -> str:
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + " " + text[end:]
    text = " ".join(text.split())
    text = re.sub(r"^(?:at|on|by|ko|to|that|ki|कि|को|about|for|,|and|:|-)+\s+", "", text, flags=re.I)
    return re.sub(r"[\s,]+(?:at|on|by|ko|को|par|पर|,)+$", "", text, flags=re.I).strip(" ,")


def split_schedule(text: str, now: datetime | None = None) -> tuple[str, dict[str, Any] | None]:
    """(what is left of the text, when). The second part is None when the text names no time."""
    now = now or datetime.now()
    spans: list[tuple[int, int]]
    if m := _DATE.search(text):
        try:
            day = datetime(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return text, None
        spans = [m.span()]
        hour, minute = (int(m[4]), int(m[5])) if m[4] else (9, 0)
        if not m[4] and (clock := _clock(text[: m.start()] + " " * (m.end() - m.start()) + text[m.end() :], now)):
            hour, minute = clock[0], clock[1]
            spans += clock[3]
        if hour > 23 or minute > 59:
            return text, None
        return _cut(text, spans), {"kind": "once", "at": day.replace(hour=hour, minute=minute, second=min(59, int(m[6] or 0))).isoformat(timespec="seconds")}
    days: list[int] | None = None
    if m := _EVERY_DAY_NAMES.search(text):
        days = sorted({_weekday(w) for w in re.findall(_WEEKDAY, m[1], re.I)})
    elif m := _WEEKDAYS.search(text):
        days = [0, 1, 2, 3, 4]
    elif m := _WEEKEND.search(text):
        days = [5, 6]
    elif m := _DAILY.search(text):
        days = list(range(7))
    if days is not None and m:
        rest = text[: m.start()] + " " * (m.end() - m.start()) + text[m.end() :]
        clock = _clock(rest, now)
        word = next((w for w in _DEFAULT if re.search(rf"{_W}{w}{_E}", m[0], re.I)), "")
        if clock:
            hour, minute, sure, extra = clock
            if word and not sure and hour <= 12:
                hour = hour % 12 + _PARTS[word]
        else:
            hour, minute, extra = _DEFAULT.get(word, 9), 0, []
        return _cut(text, [m.span(), *extra]), {"kind": "daily", "time": f"{hour:02d}:{minute:02d}", "days": days}
    if m := _EVERY.search(text):
        minutes = _minutes(m[1] or "one", m[2])
        return _cut(text, [m.span()]), {"kind": "interval", "minutes": max(1, round(minutes))}
    if m := _RELATIVE.search(text):
        amount, unit = (m[1], m[2]) if m[1] else (m[3], m[4])
        at = now + timedelta(minutes=_minutes(amount, unit))
        return _cut(text, [m.span()]), {"kind": "once", "at": at.isoformat(timespec="seconds")}
    clock, day = _clock(text, now), _DAY.search(text)
    if clock is None and not day:
        return text, None
    hour, minute, sure, spans = clock if clock else (9, 0, True, [])
    base = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if day:
        spans.append(day.span())
        word = re.sub(r"^(?:on|this|next)\s+|\s+(?:ko|को)$", "", day[1].lower())
        if word in _DAYS:
            base += timedelta(days=_DAYS[word])
            if word in ("today", "aaj", "आज") and not sure and base <= now:
                base += timedelta(hours=12)
            elif word == "tonight" and hour < 12 and clock and hour >= 5:
                base += timedelta(hours=12)
        else:
            ahead = (_weekday(word) - now.weekday()) % 7
            base += timedelta(days=ahead if ahead or base > now else 7)
    else:
        while base <= now:  # "at 5" means the next five o'clock
            base += timedelta(hours=24 if sure else 12)
    if base <= now:
        return text, None
    return _cut(text, spans), {"kind": "once", "at": base.isoformat(timespec="minutes")}


def duration(text: str) -> float | None:
    """Minutes in "10 minutes" or "aadhe ghante", for timers."""
    m = _DURATION.search(text)
    return _minutes(m[1], m[2]) if m else None


def next_time(trigger: dict[str, Any], after: datetime) -> datetime | None:
    """When a schedule fires next, or None when the clock does not decide it."""
    kind = trigger.get("kind")
    if kind == "once":
        at = datetime.fromisoformat(trigger["at"])
        return at if at > after else None
    if kind == "interval":
        return after + timedelta(minutes=max(1, int(trigger["minutes"])))
    if kind == "daily":
        hour, minute = map(int, trigger["time"].split(":"))
        days = trigger.get("days") or list(range(7))
        for ahead in range(8):
            at = (after + timedelta(days=ahead)).replace(hour=hour, minute=minute, second=0, microsecond=0)
            if at > after and at.weekday() in days:
                return at
    return None


NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def describe(trigger: dict[str, Any], now: datetime | None = None) -> str:
    kind, now = trigger.get("kind", "manual"), now or datetime.now()
    if kind == "once":
        at = datetime.fromisoformat(trigger["at"])
        ahead = (at.date() - now.date()).days
        day = {0: "today", 1: "tomorrow"}.get(ahead) or f"on {at:%A, %d %B}" + (f" {at.year}" if at.year != now.year else "")
        return f"{day} at {at:%H:%M}"
    if kind == "daily":
        days = trigger.get("days") or list(range(7))
        which = "every day" if len(days) == 7 else "on weekdays" if days == [0, 1, 2, 3, 4] else "on weekends" if days == [5, 6] else "every " + ", ".join(NAMES[d] for d in days)
        return f"{which} at {trigger['time']}"
    if kind == "interval":
        minutes = int(trigger["minutes"])
        count, unit = (minutes // 60, "hour") if minutes % 60 == 0 else (minutes, "minute")
        return f"every {unit}" if count == 1 else f"every {count} {unit}s"
    if kind == "file":
        return f"when a new file {trigger.get('pattern', '*')} appears in {trigger.get('folder')}"
    return "when JARVIS starts" if kind == "start" else "when you ask for it"
