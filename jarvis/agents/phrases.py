"""Short replies for direct commands, in the language the owner used."""

from __future__ import annotations

from typing import Any

from .intent import Language

STOPPED = {"en": "Stopped.", "hinglish": "Rok diya.", "hi": "रोक दिया।"}
ESTOP = {"en": "Emergency stop is on. Nothing will run until you reset it.", "hinglish": "Emergency stop on hai. Reset karne tak kuch nahi chalega.", "hi": "इमरजेंसी स्टॉप चालू है। रीसेट करने तक कुछ नहीं चलेगा।"}
NOTHING = {"en": "Nothing is running.", "hinglish": "Abhi kuch chal nahi raha.", "hi": "अभी कुछ नहीं चल रहा।"}
APPROVAL = {"en": "I need your approval on the screen.", "hinglish": "Screen par aapki approval chahiye.", "hi": "स्क्रीन पर आपकी मंज़ूरी चाहिए।"}

# tool or tool:action -> (Hinglish, Hindi). English uses the tool's own summary, which is always specific.
_DONE: dict[str, tuple[str, str]] = {
    "app_open": ("{name} khol diya.", "{name} खोल दिया।"),
    "web_open": ("Browser mein khol diya.", "ब्राउज़र में खोल दिया।"),
    "path_open": ("Khol diya.", "खोल दिया।"),
    "window_control:close": ("{window} band kar diya.", "{window} बंद कर दिया।"),
    "window_control:minimize": ("Window minimize kar di.", "विंडो मिनिमाइज़ कर दी।"),
    "window_control:maximize": ("Window maximize kar di.", "विंडो मैक्सिमाइज़ कर दी।"),
    "window_control:focus": ("{window} par aa gaye.", "{window} पर आ गए।"),
    "volume": ("Volume ab {level}% hai.", "वॉल्यूम अब {level}% है।"),
    "brightness": ("Brightness ab {level}% hai.", "ब्राइटनेस अब {level}% है।"),
    "screen_lock": ("Screen lock kar di.", "स्क्रीन लॉक कर दी।"),
    "power:shutdown": ("Computer thodi der mein band ho jayega. Rokne ke liye 'cancel shutdown' boliye.", "कंप्यूटर थोड़ी देर में बंद हो जाएगा। रोकने के लिए 'cancel shutdown' बोलिए।"),
    "power:restart": ("Computer thodi der mein restart hoga.", "कंप्यूटर थोड़ी देर में रीस्टार्ट होगा।"),
    "power:cancel": ("Shutdown cancel kar diya.", "शटडाउन रद्द कर दिया।"),
    "ui_click": ("{name} par click kar diya.", "{name} पर क्लिक कर दिया।"),
    "type_text": ("Likh diya.", "लिख दिया।"),
    "press_keys": ("Ho gaya.", "हो गया।"),
    "scroll": ("Ho gaya.", "हो गया।"),
    "memory_save": ("Yaad rakhunga.", "याद रखूँगा।"),
    "reminder_set": ("Theek hai, yaad dila dunga.", "ठीक है, याद दिला दूँगा।"),
    "workflow_run": ("Ho gaya.", "हो गया।"),
    "play_music": ("Chala raha hoon.", "चला रहा हूँ।"),
    "media_control": ("Ho gaya.", "हो गया।"),
    "screen_capture": ("Screenshot le liya.", "स्क्रीनशॉट ले लिया।"),
}  # fmt: skip


def reply_for(tool: str, args: dict[str, Any], data: dict[str, Any], summary: str, language: Language) -> str:
    if language == "en":
        return summary if summary.endswith((".", "!", "?")) else summary + "."
    if isinstance(data.get("say"), dict) and language in data["say"]:
        return data["say"][language]  # the tool knows how to say its numbers
    template = _DONE.get(f"{tool}:{args.get('action')}") or _DONE.get(tool)
    if not template:
        return summary
    values = {**data, **args}
    values.setdefault("window", "Window")
    try:
        return template[0 if language == "hinglish" else 1].format(**{k: values.get(k) for k in ("name", "window", "level")} | {"level": data.get("level", args.get("level"))})
    except (KeyError, IndexError):
        return summary


def language_rule(language: Language, preferred: str) -> str:
    if preferred == "en":
        return "Answer in English."
    if preferred == "hi" or language == "hi":
        return "Answer in Hindi, written in Devanagari."
    if language == "hinglish":
        return "Answer in Hinglish: everyday Hindi written in Latin letters, with common English words."
    return "Answer in the language the owner used."
