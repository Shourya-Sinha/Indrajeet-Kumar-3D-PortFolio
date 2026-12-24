"""Understands everyday commands without a model.

Rules match whole sentences, never fragments, so questions like "how do I open a file" are left
to the agents. Works for English, Hindi and Hinglish.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import quote_plus

from ..config.paths import data_file
from ..desktop.apps import is_known

Language = Literal["en", "hi", "hinglish"]


@dataclass(slots=True)
class Step:
    tool: str
    args: dict[str, Any]


@dataclass(slots=True)
class Intent:
    agent: str
    steps: list[Step] = field(default_factory=list)
    control: str = ""  # stop, estop, quiet, resume
    rule: str = ""
    language: Language = "en"
    confident: bool = True


_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_HINGLISH = set(
    "kholo kholna khol karo karna kar kardo band chalu chalao chala dikhao dikha batao bata bolo mera meri mere mujhe hai hain kya kaise kaun kitna kitni kitne kab kahan "
    "nahi nahin mat aur phir abhi zara jara likho likh dabao dhundo dhoondo dhundho aawaz awaaz awaz badhao kam zyada jyada yaad rakhna rakho aaj kal ruko ruk jao "
    "ka ki ke ko kaisa kaisi mausam gaana gaane bajao sunao subah shaam raat baje lagao jagana dilana dena liye wapas naya accha theek pehle baad "
    "sab kuch hoga chahiye wala wali apna apni isko usko yeh ye woh padho samjhao sunao hatao banao bhai par pe mein".split()
)
_POLITE = re.compile(
    r"^(?:(?:hey|hi|hello|ok|okay|arre|are|sun|suno|namaste|हे|अरे|सुनो|नमस्ते)\s+)?(?:jarvis|jarvish|जार्विस|जारविस)\b[\s,.!]*|"
    r"^(?:please|kindly|can you|could you|would you|will you|zara|jara|kripya|कृपया|ज़रा|जरा|i want you to|i need you to|mujhe|go ahead and|just|now|ab|अब)\s+|"
    r"[\s,]+(?:please|for me|now|right now|jarvis|जार्विस|abhi|अभी|na|bhai|yaar|zara|ok|okay)$"
)


def detect_language(text: str) -> Language:
    letters = [c for c in text if c.isalpha()]
    if letters and sum("\u0900" <= c <= "\u097f" for c in letters) / len(letters) > 0.3:
        return "hi"
    found = re.findall(r"[a-z]+", text.lower())
    hits = sum(w in _HINGLISH for w in found)
    return "hinglish" if hits >= 2 or (hits and len(found) <= 4) else "en"


def normalize(text: str) -> str:
    out = re.sub(r"[?!।.]+\s*$", "", text.strip().translate(_DIGITS).lower())
    out = re.sub(r"\s+", " ", out.replace("’", "'"))
    while (shorter := _POLITE.sub("", out).strip(" ,")) != out:
        out = shorter
    return out


@lru_cache(maxsize=1)
def _sites() -> dict[str, str]:
    return json.loads(data_file("sites.json").read_text(encoding="utf-8"))


FOLDERS = {
    "downloads": "Downloads", "download": "Downloads", "documents": "Documents", "document": "Documents", "desktop": "Desktop", "pictures": "Pictures",
    "photos folder": "Pictures", "music": "Music", "videos": "Videos", "home": "", "डाउनलोड": "Downloads", "डॉक्यूमेंट": "Documents", "डाउनलोड्स": "Downloads",
}  # fmt: skip
# Speech recognition writes product names in many ways, and in Hindi script.
SPOKEN = {
    "v s code": "vs code", "vs-code": "vs code", "visual code": "vs code", "वीएस कोड": "vs code", "वी एस कोड": "vs code", "विएस कोड": "vs code", "क्रोम": "chrome",
    "गूगल क्रोम": "chrome", "नोटपैड": "notepad", "यूट्यूब": "youtube", "यू ट्यूब": "youtube", "जीमेल": "gmail", "गूगल": "google", "कैलकुलेटर": "calculator",
    "फेसबुक": "facebook", "व्हाट्सएप": "whatsapp", "व्हाट्सऐप": "whatsapp", "सेटिंग्स": "settings", "सेटिंग": "settings", "टर्मिनल": "terminal", "ब्राउज़र": "browser",
    "एक्सेल": "excel", "वर्ड": "word", "पावरशेल": "powershell", "फ़ाइल एक्सप्लोरर": "file explorer", "पेंट": "paint", "गिटहब": "github", "power shell": "powershell",
    "ज़ूम": "zoom", "जूम": "zoom", "स्पॉटिफ़ाई": "spotify", "स्पॉटिफाई": "spotify", "टीम्स": "teams", "टेलीग्राम": "telegram", "इंस्टाग्राम": "instagram", "लिंक्डइन": "linkedin", "डिस्कॉर्ड": "discord", "स्लैक": "slack",
    "एज": "edge", "फ़ायरफ़ॉक्स": "firefox", "फायरफॉक्स": "firefox", "आउटलुक": "outlook", "पावरपॉइंट": "powerpoint", "वीएलसी": "vlc", "वी एल सी": "vlc", "कैमरा": "camera", "फ़ोटोज़": "photos", "टास्क मैनेजर": "task manager",
    "कंट्रोल पैनल": "control panel", "एंड्रॉइड स्टूडियो": "android studio", "पोस्टमैन": "postman", "डॉकर": "docker", "एक्लिप्स": "eclipse",
}  # fmt: skip

# Buttons are labelled in English, but named in Hindi script.
_BUTTONS = {
    "सेव": "save", "ओके": "ok", "ओक": "ok", "कैंसल": "cancel", "कैंसिल": "cancel", "क्लोज़": "close", "क्लोज": "close", "ओपन": "open", "नेक्स्ट": "next", "बैक": "back", "सबमिट": "submit", "यस": "yes", "नो": "no",
    "डिलीट": "delete", "सेंड": "send", "अप्लाई": "apply", "प्रिंट": "print", "लॉगिन": "login", "साइन इन": "sign in", "डाउनलोड": "download", "अपलोड": "upload", "सर्च": "search", "फ़ाइल": "file", "फाइल": "file", "रन": "run", "स्टार्ट": "start", "स्टॉप": "stop",
}  # fmt: skip


def spoken_name(name: str) -> str:
    name = re.sub(r"^(?:the|my|mera|meri|a|an)\s+", "", name.strip(" \"'"))
    name = re.sub(r"\s+(?:app|application|program|software|ऐप|एप)$", "", name)
    return SPOKEN.get(name, name)


def open_step(name: str) -> Step | None:
    raw = spoken_name(name)
    if not raw or len(raw) > 60 or len(raw.split()) > 6 or _SPLIT.search(raw):
        return None
    bare = re.sub(r"\s+(?:website|site|web page|वेबसाइट)$", "", raw)
    if bare in _sites():
        return Step("web_open", {"url": _sites()[bare]})
    if re.fullmatch(r"(?:https?://)?[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|in|io|dev|ai|gov|edu|co|app|me|info|tv)(?:/\S*)?", bare):
        return Step("web_open", {"url": bare if "://" in bare else f"https://{bare}"})
    folder = re.sub(r"\s+(?:folder|फोल्डर|फ़ोल्डर)$", "", raw)
    if folder in FOLDERS and (folder != raw or folder in ("downloads", "documents")):
        return Step("path_open", {"path": f"~/{FOLDERS[folder]}"})
    if is_known(raw):  # "file explorer" is a program, not a file
        return Step("app_open", {"name": raw})
    if re.search(r"\b(?:project|file|folder|document|tab|issue|pr|pull request|ticket|account|port|connection|door|link|it|this|that|yeh|ye|isko|usko)\b", raw):
        return None  # needs context, so an agent handles it
    if raw == "browser":
        return Step("web_open", {"url": "https://www.google.com"})
    return Step("app_open", {"name": raw})


Builder = Callable[[re.Match[str]], "Intent | Step | None"]
RULES: list[tuple[str, re.Pattern[str], Builder]] = []


def rule(name: str, *patterns: str) -> Callable[[Builder], Builder]:
    def add(build: Builder) -> Builder:
        for pattern in patterns:
            RULES.append((name, re.compile(pattern), build))
        return build

    return add


# -- control --------------------------------------------------------------------------------------
@rule("emergency stop", r"(?:emergency stop|kill switch|आपातकालीन रोक|इमरजेंसी स्टॉप)")
def _estop(_m):
    return Intent("main", control="estop")


@rule(
    "stop",
    r"(?:stop|cancel|abort|halt|stop (?:it|that|this|everything|all|now)|cancel (?:it|that|this|everything|all)|never ?mind)",
    r"(?:ruko|ruk ja|ruk jao|bas|bas karo|sab (?:kuch )?(?:band|rok) (?:karo|do|kar do)|rok do|cancel karo|रुको|रुक जाओ|रुक जा|बस|बस करो|सब (?:कुछ )?(?:बंद|रोक) (?:करो|दो|कर दो)|रोक दो)",
)
def _stop(_m):
    return Intent("main", control="stop")


@rule("quiet", r"(?:be quiet|shut up|stop (?:talking|speaking)|quiet|silence|chup|chup ho jao|chup raho|चुप|चुप हो जाओ|चुप रहो)")
def _quiet(_m):
    return Intent("main", control="quiet")


# -- volume, brightness, power ------------------------------------------------------------------------
_VOL = r"(?:volume|sound|awaaz|awaz|aawaz|आवाज़|आवाज|वॉल्यूम)"


@rule("volume set", rf"(?:set |turn |change |put )?(?:the )?(?:system )?{_VOL} (?:to |at |ko )?(\d{{1,3}}) ?(?:%|percent|प्रतिशत)?(?: (?:par|pe|पर))?(?: (?:karo|kar do|rakho|set karo|करो|कर दो))?")
def _vol_set(m):
    return Step("volume", {"action": "set", "level": min(100, int(m[1]))})


@rule("volume up", rf"(?:(?:turn|crank) (?:up )?(?:the )?{_VOL}(?: up)?|(?:increase|raise) (?:the )?{_VOL}|{_VOL} (?:up|badhao|badha do|tez karo|zyada karo|बढ़ाओ|बढ़ा दो|तेज़ करो|तेज करो)|louder)")
def _vol_up(m):
    return Step("volume", {"action": "down" if "down" in m[0] else "up"})


@rule("volume down", rf"(?:turn (?:down (?:the )?{_VOL}|(?:the )?{_VOL} down)|(?:decrease|lower|reduce) (?:the )?{_VOL}|{_VOL} (?:down|kam karo|kam kar do|dheere karo|कम करो|कम कर दो|धीमी करो)|quieter)")
def _vol_down(_m):
    return Step("volume", {"action": "down"})


@rule("mute", rf"(?:mute(?: (?:the )?(?:{_VOL}|computer|pc|audio))?|{_VOL} (?:mute|band) (?:karo|kar do)|mute karo|म्यूट करो|आवाज़ बंद करो)")
def _mute(_m):
    return Step("volume", {"action": "mute"})


@rule("unmute", rf"(?:unmute(?: (?:the )?(?:{_VOL}|computer|pc|audio))?|unmute karo|{_VOL} chalu karo|अनम्यूट करो)")
def _unmute(_m):
    return Step("volume", {"action": "unmute"})


@rule("brightness", r"(?:set |turn |change )?(?:the )?(?:screen )?(?:brightness|ब्राइटनेस) (?:to |ko )?(\d{1,3}) ?(?:%|percent|प्रतिशत)?(?: (?:par|pe|पर))?(?: (?:karo|kar do|करो|कर दो))?")
def _bright(m):
    return Step("brightness", {"level": min(100, int(m[1]))})


# -- everyday things, many with the words of the first JARVIS ------------------------------------------------------
_NOW = r"(?: (?:right now|now|today|abhi|aaj|please))?"


@rule("volume level", rf"(?:what(?:'s| is) the |check (?:the )?)?{_VOL}(?: level)?(?: (?:kitna|kitni) hai| (?:कितना|कितनी) है)?")
def _vol_get(m):
    return Step("volume", {"action": "get"}) if re.search(r"what|check|level|kitn|कितन", m[0]) else None


@rule("brightness level", r"(?:what(?:'s| is) the |check (?:the )?)(?:screen )?brightness(?: level)?|brightness kitni hai|ब्राइटनेस कितनी है")
def _bright_get(_m):
    return Step("brightness", {})


@rule("battery", r"(?:(?:check|what(?:'s| is)|show|how is) (?:the |my )?battery(?: (?:level|percentage|percent|status))?|how much battery (?:is left|do i have|left)|battery(?: (?:level|percentage|status))?(?: (?:kitni|kitna) (?:hai|bachi hai|percent hai)| batao| check karo)?|बैटरी (?:कितनी है|कितनी बची है|बताओ))")
def _battery(_m):
    return Step("system_status", {"only": "battery"})


@rule("internet speed", r"(?:check|test|measure|what(?:'s| is)|run)? ?(?:the |my |a )?(?:internet|net|wifi|wi-fi|connection)(?: ki)? speed(?: test)?(?: (?:check karo|test karo|batao|kitni hai|kya hai))?|(?:run a )?speed ?test(?: karo)?|इंटरनेट (?:की )?स्पीड (?:बताओ|चेक करो|कितनी है)")
def _speed(_m):
    return Step("internet_speed", {})


@rule("network", r"(?:what(?:'s| is)|find|show|check|tell me) my (?:public )?ip(?: address)?|(?:mera |my )?ip address(?: kya hai| batao)?|(?:am i online|is (?:the |my )?(?:internet|wifi|net) (?:working|on|up)|internet (?:chal raha hai(?: kya)?|check karo))|(?:मेरा )?आईपी एड्रेस (?:क्या है|बताओ)|इंटरनेट चल रहा है(?: क्या)?")
def _network(_m):
    return Step("network_info", {})


_WHEN = r"(?: (today|tomorrow|this week|right now|now|aaj|kal|आज|कल))?"


@rule(
    "weather",
    rf"(?:(?:what(?:'s| is)|how(?:'s| is)|check|tell me|show(?: me)?) )?(?:the )?weather(?: forecast| report)?(?: like)?{_WHEN}(?: (?:in|at|of|for) (?:the )?([\w .\u0900-\u097f-]{{2,50}}?))?{_WHEN}",
    r"(?:(aaj|kal|आज|कल) )?(?:([\w .\u0900-\u097f-]{2,40}?) (?:ka|ke|mein|me|का|में) )?(?:(aaj|kal|आज|कल) )?(?:ka |का )?(?:mausam|मौसम)(?: (?:kaisa hai|kaisa rahega|batao|kya hai|कैसा है|कैसा रहेगा|बताओ))?",
    r"(?:will it rain|is it going to rain)(?: (today|tomorrow))?(?: in ([\w .-]{2,50}?))?(?: (today|tomorrow))?|kya (?:(aaj|kal) )?baarish hogi",
)
def _weather(m):
    words = [g for g in m.groups() if g]
    day = next(({"tomorrow": "tomorrow", "kal": "tomorrow", "कल": "tomorrow", "this week": "week"}.get(w, "today") for w in words if re.fullmatch(r"today|tomorrow|this week|right now|now|aaj|kal|आज|कल", w)), "today")
    place = next((w for w in words if not re.fullmatch(r"today|tomorrow|this week|right now|now|aaj|kal|आज|कल", w)), "")
    return Step("weather", {k: v for k, v in (("place", place), ("day", day)) if v and v != "today"})


_THING = r"(?:music|song|songs|video|gaana|gana|gaane|gane|गाना|गाने|म्यूजिक|म्यूज़िक|वीडियो)"


@rule("media", rf"(pause|resume|play|continue)(?: (?:the |this |my )?{_THING})?|{_THING} (?:ko )?(roko|rok do|band karo|pause karo|chalu karo|resume karo|chalao|bajao|रोको|रोक दो|चालू करो|चलाओ|बजाओ)|(next|skip|agla|agli|अगला)(?: (?:the |this )?{_THING})?(?: (?:chalao|lagao|चलाओ))?|(previous|pichla|pichli|last|पिछला) {_THING}(?: (?:chalao|lagao|चलाओ))?")
def _media(m):
    return Step("media_control", {"action": "next" if m[3] else "previous" if m[4] else "play_pause"})


@rule("play", r"play (?:me )?(?:some |the |a )?(.{2,100}?)(?: (?:on|in|from) (youtube|spotify))?", r"()(.{2,100}?) (?:bajao|baja do|बजाओ)", rf"()(.{{2,100}}?) (?:ka |ke |का |के )?{_THING} (?:bajao|baja do|sunao|chalao|laga do|lagao|बजाओ|सुनाओ|चलाओ|लगाओ)", r"(youtube|spotify|यूट्यूब) (?:par|pe|पर) (.{2,100}?) (?:bajao|baja do|sunao|chalao|laga do|lagao|play karo|बजाओ|सुनाओ|चलाओ|लगाओ)")
def _play(m):
    service, query = (m[2], m[1]) if m[0].startswith("play") else (m[1], m[2])
    if not m[0].startswith("play"):
        query = re.sub(rf" (?:ka |ke |का |के )?{_THING}$", "", query)
    if re.search(r"\b(?:game|store|with|it|this|that|test|tests|timer|alarm|scan|workflow|server|volume|brightness)\b|टेस्ट|टाइमर", query) or query in ("a", "the"):
        return None
    return Step("play_music", {"query": query, **({"service": service} if service == "spotify" else {})})


@rule("camera", r"(?:look|see) (?:through|with) (?:the |my )?(?:camera|webcam)|what (?:do|can) you see (?:in|through|on|with) (?:the |my )?(?:camera|webcam)|(?:camera|webcam) (?:se dekho|mein kya (?:hai|dikh raha hai))|कैमरे (?:से देखो|में क्या है)")
def _camera(_m):
    return Step("camera_look", {})


@rule("busy programs", rf"what(?:'s| is) (?:using|eating|taking)(?: up)?(?: all| most of)?(?: (?:my|the))? (memory|ram|cpu|processor){_NOW}|(?:sabse )?(?:zyada )?(ram|memory|cpu) (?:kaun|kya) (?:use kar raha hai|kha raha hai)")
def _busy(m):
    return Step("process_list", {"sort": "memory" if (m[1] or m[2]) in ("memory", "ram") else "cpu", "limit": 8})


@rule("open programs", r"(?:what|which) (?:apps|programs|applications|windows) are (?:running|open)|(?:list|show)(?: me)? (?:the |all )?(?:running|open) (?:apps|programs|applications|windows)|kaun ?se (?:app|apps|program) (?:chal rahe|khule) hain")
def _open_programs(_m):
    return Step("window_list", {})


@rule("alarm", r"(?:set |put )?(?:an |the )?alarm (?:for |at )?(.{2,60})", r"(?:wake me(?: up)?) (.{2,60})", r"(.{2,60}?) (?:ka |का )?(?:alarm|अलार्म) (?:laga(?:o|do| do)|set karo|लगाओ|लगा दो|सेट करो)", r"(?:mujhe |मुझे )?(.{2,60}?) (?:jaga(?:na| dena| do)|utha(?:na| dena| do)|जगा(?:ना| देना)|उठा(?:ना| देना))")
def _alarm(m):
    from ..automation.when import describe, split_schedule

    body = m[1] if re.search(r"\b(?:at|in|after|every|baad|baje)\b|बजे|बाद", m[1]) else f"at {m[1]}"
    hour = re.search(r"(?<!\d)(\d{1,2})(?:[:.]\d{2})?(?!\d)", body)
    if hour and 4 <= int(hour[1]) <= 11 and not re.search(r"[ap]\.?m\b|morning|noon|evening|night|subah|dopahar|sha*m\b|raat|minute|hour|ghant|सुबह|दोपहर|शाम|रात|मिनट|घंट", body):
        body += " subah"  # an alarm "at 6" is one for the morning
    rest, trigger = split_schedule(body)
    if trigger is None or trigger["kind"] == "interval" or len(rest) > 30:
        return None
    return Step("reminder_set", {"text": rest or "Alarm", "when": trigger["at"].replace("T", " ") if trigger["kind"] == "once" else describe(trigger), "alarm": True})


# Keys of the usual browsers, with the words that people say instead.
_PRESS = {
    "ctrl+t": r"(?:open )?(?:a )?new tab(?: kholo| khol do)?|naya tab (?:kholo|khol do)|नया टैब (?:खोलो|खोल दो)",
    "ctrl+w": r"(?:close|remove) (?:this |the |current )?tab|(?:ye |yeh |is )?tab (?:ko )?band (?:karo|kar do)|(?:यह |ये )?टैब बंद (?:करो|कर दो)",
    "ctrl+shift+t": r"(?:reopen|restore) (?:the )?(?:last |closed )*tab|band tab (?:wapas|phir se) kholo",
    "ctrl+tab": r"(?:switch to |go to )?(?:the )?next tab(?: par jao)?|agl[ae] tab(?: par jao)?|अगल[ाे] टैब(?: पर जाओ)?",
    "ctrl+shift+tab": r"(?:switch to |go to )?(?:the )?(?:previous|last) tab(?: par jao)?|pichl[ae] tab(?: par jao)?|पिछल[ाे] टैब(?: पर जाओ)?",
    "ctrl+r": r"(?:refresh|reload)(?: (?:the |this )?(?:page|tab|website))?|(?:page|website) (?:refresh|reload) (?:karo|kar do)|पेज रिफ्रेश (?:करो|कर दो)",
    "alt+left": r"go back|(?:back|peeche|piche) jao|पीछे जाओ",
    "alt+right": r"go forward|(?:forward|aage) jao|आगे जाओ",
    "ctrl+plus": r"zoom in(?: karo)?|ज़ूम इन(?: करो)?", "ctrl+minus": r"zoom out(?: karo)?|ज़ूम आउट(?: करो)?", "ctrl+0": r"(?:reset|normal) (?:the )?zoom|zoom reset karo",
    "ctrl+h": r"(?:open |show )(?:the |my )?(?:browser )?history|history (?:kholo|dikhao)",
    "ctrl+shift+o": r"(?:open |show )(?:the |my )?bookmarks|bookmarks (?:kholo|dikhao)",
    "ctrl+shift+n": r"(?:open )?(?:a |new )*(?:private|incognito|inprivate) (?:window|tab)(?: kholo)?",
    "ctrl+shift+i": r"(?:open )?(?:the )?(?:dev|developer) ?tools(?: kholo)?",
    "f11": r"(?:exit |leave )?full ?screen(?: mode| karo| hatao)?",
    "ctrl+home": r"scroll to (?:the )?(?:top|start|beginning)|go to the top|(?:sabse )?(?:upar|shuruat) (?:par )?jao|शुरुआत पर जाओ",
    "ctrl+end": r"scroll to (?:the )?(?:bottom|end)|go to the bottom|(?:sabse neeche|ant) (?:par )?jao|अंत पर जाओ",
    "right": r"(?:skip|seek) forward|aage badhao|आगे बढ़ाओ", "left": r"(?:skip|seek) back(?:ward)?|peeche karo|पीछे करो",
}
for _keys, _words in _PRESS.items():
    RULES.append(("browser keys", re.compile(_words), lambda _m, keys=_keys: Step("press_keys", {"keys": keys})))


_PC = r"(?:the |my |this )?(?:computer|pc|laptop|system|machine|कंप्यूटर|लैपटॉप|पीसी|सिस्टम)"


@rule("lock", r"(?:lock (?:the |my )?(?:screen|computer|pc|laptop)|(?:screen|computer|laptop|pc|स्क्रीन|कंप्यूटर) (?:lock|लॉक) (?:karo|kar do|करो|कर दो))")
def _lock(_m):
    return Step("screen_lock", {})


@rule("shutdown", rf"(?:(?:shut ?down|power off|turn off|switch off) {_PC}|shut ?down|{_PC} (?:shutdown|shut down|band|बंद|शटडाउन) (?:karo|kar do|करो|कर दो))")
def _shutdown(_m):
    return Step("power", {"action": "shutdown"})


@rule("cancel shutdown", r"(?:cancel|abort|stop) (?:the )?(?:shut ?down|restart|reboot)|(?:shut ?down|restart) (?:cancel|rok) (?:karo|do|kar do)|शटडाउन (?:रोको|कैंसल करो)")
def _no_shutdown(_m):
    return Step("power", {"action": "cancel"})


@rule("restart", rf"(?:(?:restart|reboot) {_PC}|{_PC} (?:restart|reboot|रीस्टार्ट) (?:karo|kar do|करो|कर दो))")
def _restart(_m):
    return Step("power", {"action": "restart"})


@rule("sleep", rf"(?:put {_PC} to sleep|{_PC} (?:ko )?(?:sleep|sula) (?:karo|kar do|do|mode mein dalo))")
def _sleep(_m):
    return Step("power", {"action": "sleep"})


# -- status ------------------------------------------------------------------------------------------
_PART = r"(?:cpu|processor|ram|memory|disk|gpu|सीपीयू|रैम|मेमोरी|मेमरी|डिस्क)"


@rule(
    "system status",
    r"(?:(?:what(?:'s| is)|show|check|tell me|get|how is|how's) )?(?:me )?(?:the |my )?(?:system|computer|pc|laptop) (?:status|health|performance|stats|doing)",
    r"(?:(?:what(?:'s| is)|show|check|how (?:much|is)) )?(?:me )?(?:the |my )?(?:current )?(?:cpu|ram|memory|disk|gpu|battery|network)(?: (?:usage|status|level|load|space|percentage|percent))?(?: (?:is )?(?:free|left|used|available))?",
    r"(?:cpu|ram|memory|disk|battery|gpu|बैटरी|रैम|सीपीयू|डिस्क) (?:kitni|kitna|usage|status|कितनी|कितना)(?: (?:hai|bachi hai|free hai|use ho raha hai|batao|dikhao|है|बची है|खाली है))?",
    r"(?:system|computer|सिस्टम|कंप्यूटर) (?:ka |का )?(?:status|haal|हाल|स्टेटस) (?:batao|dikhao|kya hai|बताओ|दिखाओ|क्या है)",
    rf"(?:how much )?{_PART}(?:(?:,| and| aur| और) {_PART})* (?:is (?:being )?used|(?:kitni|kitna|kitne) (?:use|istemal) (?:ho|kar) (?:rahi|raha|rahe) (?:hai|hain)|(?:कितनी|कितना|कितने) (?:यूज़?|इस्तेमाल) हो (?:रही|रहा|रहे) (?:है|हैं))",
)
def _status(_m):
    return Step("system_status", {})


@rule("time", r"(?:what(?:'s| is) the time|what time is it|time (?:kya|batao)(?: (?:hua|hai))?|kitne baje hain?|samay kya hai|(?:समय|टाइम) (?:क्या|बताओ)(?: (?:हुआ|है))?(?: है)?|कितने बजे हैं)", r"(?:what(?:'s| is) (?:the |today's )?date(?: today)?|what day is (?:it|today)|aaj (?:kya|kaun si|kaunsi) (?:date|tarikh|tareekh|din) hai|aaj ki (?:date|tarikh) kya hai|आज (?:क्या|कौन सी|कौन सा) (?:तारीख|दिन) है|आज की तारीख क्या है)")
def _time(_m):
    return Step("clock", {})


# -- windows and apps -----------------------------------------------------------------------------------
@rule("minimize", r"(?:minimi[sz]e|hide) (?:the |this )?(?:current |active )?window|window (?:ko )?minimi[sz]e (?:karo|kar do)|विंडो (?:को )?मिनिमाइज़? (?:करो|कर दो)")
def _min(_m):
    return Step("window_control", {"action": "minimize"})


@rule("maximize", r"maximi[sz]e (?:the |this )?(?:current |active )?window|window (?:ko )?maximi[sz]e (?:karo|kar do)|(?:make it |go )?full ?screen (?:window|karo)")
def _max(_m):
    return Step("window_control", {"action": "maximize"})


@rule("window named", r"(minimi[sz]e|maximi[sz]e|restore) ([\w .+#-]{2,40})", r"([\w .+#-]{2,40}?) (?:ko )?(minimi[sz]e|maximi[sz]e) (?:karo|kar do)")
def _win(m):
    first, second = m[1], m[2]
    action, name = (first, second) if first[:4] in ("mini", "maxi", "rest") else (second, first)
    return Step("window_control", {"action": action.replace("sz", "z").replace("ise", "ize"), "window": spoken_name(name)})


@rule("switch", r"(?:switch|go|jump|change) (?:back )?to (?:the )?([\w .+#-]{2,40}?)(?: window| app)?", r"(?:focus|bring up)(?: on)? (?:the )?([\w .+#-]{2,40}?)(?: window)?", r"([\w .+#-]{2,40}?) (?:par|pe) (?:jao|switch karo|le chalo)")
def _switch(m):
    name = spoken_name(m[1])
    if re.search(r"\b(?:model|provider|mode|language|branch|tab|local|cloud|gemini|ollama|line|sleep)\b", name):
        return None
    return Step("window_control", {"action": "focus", "window": name})


@rule("close window", r"close (?:the |this )?(?:current |active )?window|(?:yeh |ye |is )?window (?:ko )?band (?:karo|kar do)|(?:यह |ये )?विंडो बंद (?:करो|कर दो)")
def _close_this(_m):
    return Step("window_control", {"action": "close"})


@rule("close", r"(?:close|quit|exit) (?:the )?([\w .+#-]{2,40}?)(?: app| window)?", r"([\w .+#\u0900-\u097f-]{2,40}?) (?:ko |को )?(?:band|close|बंद|बन्द|क्लोज़) (?:karo|kar do|kardo|करो|कर दो|करदो)")
def _close(m):
    name = spoken_name(m[1])
    if re.search(r"\b(?:tab|file|project|issue|pr|everything|all|sab|it|this|yeh|ye|connection|port|wifi|bluetooth|light|lights)\b", name):
        return None
    return Step("window_control", {"action": "close", "window": name})


# -- mouse, keyboard, screen -------------------------------------------------------------------------------
@rule(
    "click",
    r"(?:(double|right)[ -]?)?click (?:on )?(?:the )?[\"']?([\w &.+-]{1,40}?)[\"']?(?: (?:button|link|menu|icon|tab|checkbox|option|field|item))?",
    r"(?:press|hit|push) (?:the )?()[\"']?([\w &.+-]{1,40}?)[\"']? button",
    r"()([\w &.+\u0900-\u097f-]{1,40}?) (?:button |बटन )?(?:par |pe |पर )?(?:click|क्लिक) (?:karo|kar do|करो|कर दो)",
    r"()([\w &.+\u0900-\u097f-]{1,40}?) (?:button|बटन) (?:dabao|daba do|दबाओ|दबा दो)",
)
def _click(m):
    if m[2] in ("here", "there", "it", "this", "that", "mouse", "yahan", "wahan"):
        return None
    return Step("ui_click", {"name": _BUTTONS.get(m[2], m[2]), **({"kind": m[1]} if m[1] else {})})


@rule("scroll", r"scroll (up|down)(?: (?:a bit|a little|more|the page))?|(?:page )?(neeche|niche|upar|oopar|नीचे|ऊपर) (?:scroll )?(?:karo|scroll|स्क्रॉल करो|करो)")
def _scroll(m):
    word = m[1] or m[2]
    return Step("scroll", {"direction": "up" if word in ("up", "upar", "oopar", "ऊपर") else "down"})


@rule("type", r"(?:type|write down|likho|टाइप करो|लिखो)(?: this)?[: ]+[\"']?(.{1,500}?)[\"']?", r"[\"']?(.{1,300}?)[\"']? (?:type karo|likho|likh do|टाइप करो|लिखो|लिख दो)")
def _type(m):
    text = m[1].strip()
    if re.match(r"(?:a|an|the|some|me|code|function|program|script|email|letter|test|tests|ek|कोड|एक)\b", text):
        return None  # "write a function" is a request, not dictation
    return Step("type_text", {"text": text})


_KEY = r"(?:ctrl|control|alt|shift|win|windows|enter|return|escape|esc|tab|space|spacebar|backspace|delete|home|end|page up|page down|up|down|left|right|f\d{1,2}|[a-z0-9])"


@rule("keys", rf"(?:press|hit) (?:the )?({_KEY}(?:(?: ?\+ ?| plus | and | ){_KEY}){{0,3}})(?: key)?", rf"({_KEY}(?:(?: ?\+ ?| plus ){_KEY}){{0,3}}) (?:key )?(?:dabao|press karo|दबाओ)")
def _keys(m):
    keys = re.sub(r"page (up|down)", r"page\1", m[1])
    parts = [p for p in re.split(r" ?\+ ?| plus | and | ", keys) if p]
    return Step("press_keys", {"keys": "+".join(parts)})


_CLIP = r"(?:copy|cut|paste|undo|redo|save|select all)"


@rule("edit keys", rf"({_CLIP})(?: (?:it|this|that|here|the file|the page))?", rf"({_CLIP}) (?:karo|kar do)")
def _edit(m):
    keys = {"copy": "ctrl+c", "cut": "ctrl+x", "paste": "ctrl+v", "undo": "ctrl+z", "redo": "ctrl+y", "save": "ctrl+s", "select all": "ctrl+a"}
    return Step("press_keys", {"keys": keys[m[1]]})


@rule("screenshot", r"(?:take|capture|grab) (?:a |the )?screen ?shot|screen ?shot (?:lo|le lo|लो|ले लो)|स्क्रीनशॉट (?:लो|ले लो)")
def _shot(_m):
    return Step("screen_capture", {})


@rule(
    "describe screen",
    r"(?:what(?:'s| is)|what do you see|describe|summari[sz]e|explain|read)(?: is)?(?: on)? (?:the |my |this |current )*screen",
    r"(?:meri |mere )?screen (?:par|pe|ko|mein)? ?(?:kya hai|summari[sz]e karo|samjhao|padho|dekho)(?: batao)?|(?:मेरी )?स्क्रीन (?:पर|को)? ?(?:क्या है|समझाओ|पढ़ो|देखो)",
)
def _screen(_m):
    return Step("screen_look", {"question": "Summarize what is on the screen."})


# -- files, web, memory, developer ----------------------------------------------------------------------------
@rule(
    "undo file change", r"(?:undo|take back|reverse) (?:the |your |my )?last (?:file change|change to (?:a |the |my )?files?|file (?:edit|move|rename|operation)|move|rename)",
    r"(?:last |pichla |aakhri )?file (?:change|badlav) (?:undo|wapas) (?:karo|kar do)", r"(?:पिछला |आखिरी |आख़िरी )?फ़?ाइल (?:का )?बदलाव (?:वापस|अनडू) (?:करो|कर दो)",
)
def _undo_file(_m):
    return Step("file_undo", {})


@rule("read clipboard", r"(?:read|show)(?: me)? (?:my |the )?clipboard", r"what(?:'s| is) (?:on|in) (?:my |the )?clipboard", r"clipboard (?:mein|me|par|pe) kya hai", r"(?:clipboard|क्लिपबोर्ड) (?:में|पर) क्या है")
def _clipboard(_m):
    return Step("clipboard", {"action": "read"})


@rule(
    "find in files",
    r"(?:find|search|show|list|look for)(?: me)?(?: all| the| my)* (?:files|documents|notes) (?:containing|that (?:contain|mention)|which (?:contain|mention)|mentioning|with the (?:words?|text|phrase)|about) [\"']?(.{2,80}?)[\"']?",
    r"which (?:file|document)s? (?:contains?|mentions?|ha(?:s|ve)) (?:the (?:words?|text) )?[\"']?(.{2,80}?)[\"']?(?: in it)?", r"(?:search|look)(?: inside| in| through) (?:my |the |all )*(?:files|documents|notes) for [\"']?(.{2,80}?)[\"']?",
    r"(?:kis|kaun ?si|konsi) file (?:mein|me) [\"']?(.{2,60}?)[\"']? (?:likha )?hai", r"(?:meri |sab |sabhi )?files? (?:mein|me) [\"']?(.{2,60}?)[\"']? (?:dhundo|dhoondo|dhundho|khojo|search karo|find karo)",
    r"(?:किस|कौन ?सी) फ़?ाइल में (.{2,60}?) (?:लिखा )?है", r"(?:मेरी |सब |सभी )?फ़?ाइलों? में (.{2,60}?) (?:खोजो|ढूंढो|ढूँढो|ढूंढ़ो|सर्च करो)",
)
def _find_inside(m):
    return Step("file_search", {"query": m[1], "where": "content"})


@rule("find file", r"(?:find|locate|search(?: for)?|look for) (?:my |the |a )?(?:file|files|document|documents|folder)(?: (?:named|called|for))? [\"']?(.{2,80}?)[\"']?", r"(?:find|locate) my ([\w -]{2,40}?)(?: file| document)?", r"([\w .-]{2,60}?) (?:file |naam ki file )(?:dhundo|dhoondo|khojo|find karo)")
def _find(m):
    return Step("file_search", {"query": m[1]})


@rule("web search", r"search (?:the web|online|the internet|web|on google) for (.{2,150})")
def _web_search(m):
    return Step("web_search", {"query": m[1]})


@rule("google", r"google (.{2,150})", r"google (?:par|pe) (.{2,120}?) (?:search karo|dhundo|khojo)", r"(.{2,120}?) (?:google|ko google) (?:par |pe )?(?:search )?karo")
def _google(m):
    return Step("web_open", {"url": f"https://www.google.com/search?q={quote_plus(m[1])}"})


@rule("youtube", r"(?:search|find) (.{2,120}?) on youtube|(?:search youtube for) (.{2,120})", r"youtube (?:par|pe) (.{2,120}?) (?:search karo|dhundo)", r"यूट्यूब पर (.{2,120}?) (?:सर्च करो|खोजो)")
def _youtube(m):
    return Step("web_open", {"url": f"https://www.youtube.com/results?search_query={quote_plus(next(g for g in m.groups() if g))}"})


@rule("remember", r"(?:remember|note|keep in mind)(?: that)?[:,]? (.{3,1000})", r"(?:yaad (?:rakhna|rakho|rakh lo)|याद (?:रखना|रखो|रख लो))(?: ki| कि)?[:,]? (.{3,1000})", r"(.{3,1000}?) (?:yaad (?:rakhna|rakho|rakh lo)|याद (?:रखना|रखो|रख लो))")
def _remember(m):
    text = m[1].strip()
    if re.match(r"(?:when|what|how|who|where|to|the time)\b", text):
        return None
    kind = "instruction" if re.match(r"(?:always|never|hamesha|kabhi|हमेशा|कभी)\b", text) else "preference" if re.search(r"\b(?:prefer|like|love|hate|favou?rite|pasand|पसंद)", text) else "fact"
    return Step("memory_save", {"text": text, "kind": kind})


# -- reminders and timers ----------------------------------------------------------------------------------------
def _remind(body: str) -> Step | None:
    """'call mom at 5 pm' -> what and when. Without a time an agent asks for it."""
    from ..automation.when import describe, split_schedule

    rest, trigger = split_schedule(body)
    if trigger is None or len(rest) > 250:
        return None
    text = re.sub(r"^(?:to|that|ki|कि)\s+", "", rest) or "Reminder"  # "Remind me in 20 minutes": the time alone says enough
    # The tool reads the time itself, so it gets it as a fixed date, not as "in 10 minutes" of some moment ago.
    when = trigger["at"].replace("T", " ") if trigger["kind"] == "once" else describe(trigger)
    return Step("reminder_set", {"text": text, "when": when})


@rule("reminder", r"(?:remind me|set a reminder|reminder)(?: to| that| about| for|:)? (.{3,300})", r"(.{3,120}?),? remind me(?: to| that| about)? (.{2,250})")
def _reminder(m):
    return _remind(m[1] if m.lastindex == 1 else f"{m[1]} {m[2]}")


@rule(
    "reminder",
    r"(?:mujhe |मुझे )?(.{3,120}?) (?:yaad dila(?:na|o|dena| dena)|remind kar(?:na|o|do| do| dena)|याद दिला(?:ना|ओ|देना| देना))(?: (?:ki|ke|कि))? (.{2,250})",
    r"(?:mujhe |मुझे )?(.{3,300}?) (?:yaad dila(?:na|o|dena| dena)|remind kar(?:na|o|do| do| dena)|याद दिला(?:ना|ओ|देना| देना))",
)
def _reminder_hi(m):
    body = m[1] if m.lastindex == 1 else f"{m[1]} {m[2]}"
    return _remind(re.sub(r"\s(?:ki|ke liye|कि|के लिए|की)$", "", body))


@rule("timer", r"(?:set |start |put )?(?:a |the )?timer (?:for |of )?(.{3,40})", r"(?:set |start )?(?:a |an )?(.{3,30}?) timer", r"(.{3,40}?) (?:ka |का )?(?:timer|टाइमर) (?:laga(?:o|do| do)|set karo|shuru karo|लगाओ|लगा दो|सेट करो)")
def _timer(m):
    from ..automation.when import duration

    if (minutes := duration(m[1])) is None or minutes > 1440:
        return None
    length = m[1].strip()
    text = f"{length} का टाइमर पूरा हुआ" if "टाइमर" in m[0] else f"{length} ka timer pura ho gaya" if re.search(r"\bka timer\b|timer (?:laga|set karo|shuru)", m[0]) else f"Your timer for {length} is over"
    return Step("reminder_set", {"text": text, "when": f"in {length}", "alarm": True})


@rule("git status", r"(?:check|show|run|what(?:'s| is))? ?(?:me )?(?:the |my )?git status(?: (?:in|and|on|using|from) (?:the )?(?:powershell|terminal|cmd|command prompt))?|git (?:ka )?status (?:dikhao|batao|check karo|दिखाओ|बताओ)|(?:(?:पावरशेल|टर्मिनल) में )?गिट स्टेटस (?:दिखाओ|बताओ|चेक करो)")
def _git(_m):
    return Step("terminal_run", {"command": "git status"})


@rule("run tests", r"(?:run|execute|start) (?:all |the |my )*(?:unit )?tests?(?: suite)?(?: (?:again|for (?:this|the|my) project|in this project))?|(?:saare |sab )?tests? (?:chalao|run karo|चलाओ)|टेस्ट (?:चलाओ|रन करो)")
def _tests(_m):
    return Step("project_test", {})


@rule("scan project", r"(?:scan|run a (?:security )?scan (?:of|on)|check the security of) (?:this|the|my) (?:project|repo|repository|code|codebase)(?: again)?", r"(?:is |mere |apne )?(?:project|code) (?:ko |ka )?scan (?:karo|kar do)", r"(?:इस |मेरे )?(?:प्रोजेक्ट|कोड) (?:को |का )?स्कैन (?:करो|कर दो)")
def _scan(_m):
    return Step("code_scan", {})


@rule(
    "check computer", r"(?:check|look at) (?:this|the|my) (?:computer|pc|laptop) for (?:any )?(?:signs of )?(?:an? )?(?:attacks?|hackers?|intruders?|break-?ins?)", r"(?:is|was|has) my (?:computer|pc|laptop) (?:been )?hacked",
    r"(?:kya )?mera (?:computer|pc|laptop) hack (?:hua|ho gaya|ho chuka)(?: hai)?(?: kya)?", r"(?:क्या )?मेरा (?:कंप्यूटर|कम्प्यूटर|लैपटॉप|पीसी) हैक (?:हुआ|हो गया|हो चुका)(?: है)?(?: क्या)?",
)
def _hacked(_m):
    return Step("events_check", {"hours": 72})


@rule("open", r"(?:open|launch|start|run|fire up)(?: up)? (.{2,80})", r"([\w .+#\u0900-\u097f:/-]{2,60}?) (?:ko |को )?(?:kholo|khol do|kholna|khol|open karo|open kar do|open kardo|chalu karo|start karo|launch karo|खोलो|खोल दो|खोलना|ओपन करो|चालू करो|शुरू करो)", r"(?:kholo|खोलो) (.{2,60})")
def _open(m):
    if re.match(r"(?:run|start)", m[0]) and re.search(r"\b(?:scan|test|server|build|analysis|script|command|workflow|timer|listening|task|review|conversation|over|again)\b", m[1]):
        return None
    return open_step(m[1])


_NEGATED = re.compile(r"\b(?:don't|do not|dont|never(?! ?mind)|mat|nahi|nahin)\b|(?:^|\s)(?:मत|नहीं)(?:\s|$)")
_SPLIT = re.compile(r"\s*(?:,\s*)?(?:\band then\b|\bthen\b|\band\b|\baur phir\b|\baur\b|\bphir\b|और फिर|\sऔर\s|\sफिर\s)\s*")


def _match(text: str) -> tuple[str, Intent | Step] | None:
    for name, pattern, build in RULES:
        found = pattern.fullmatch(text)
        if found and (result := build(found)) is not None:
            return name, result
    return None


# -- choosing an agent for everything else --------------------------------------------------------------------
_TOPICS: dict[str, re.Pattern[str]] = {
    "security": re.compile(r"vulnerab|exploit|\bsecur|pentest|penetration|\bcve\b|\bxss\b|sql ?injection|\bcsrf\b|\bssrf\b|\bidor\b|secrets?\b|nmap|nuclei|burp|malware|phishing|owasp|\bauth(?:entication|orization)? (?:bug|flaw|issue|problem|hole)|threat|\bhack|\battack|\bvirus|yara|harden|\bscan (?:this|the|my|our|a) (?:project|repo|code|app\b|website|site|computer|network|port|server)|सुरक्षा|हैक"),
    "coding": re.compile(r"\bcode\b|\bbug\b|\bfunction|\brefactor|\bcompil|stack ?trace|\bexception\b|\berror\b|\bclass\b|\bapi\b|\bendpoint|\bcommit\b|pull request|\bdiff\b|\bgit\b|\bbranch\b|unit test|\btests?\b|\bfix\b|\bfail(?:s|ed|ing)?\b|\bdebug|\bbuild\b|spring|django|flask|fastapi|react|angular|\bvue\b|next\.?js|nestjs|express|flutter|docker|kubernetes|\bsql\b|\bquery\b|java\b|python|typescript|javascript|repo(?:sitory)?\b|project|कोड|प्रोजेक्ट"),
    "vision": re.compile(r"\bscreen\b|screenshot|\bimage\b|\bpicture\b|\blook at\b|what do you see|स्क्रीन|तस्वीर"),
    "desktop": re.compile(r"\bclick|\bbutton\b|\bwindow\b|\bmouse\b|\bdrag\b|\bselect\b|\bmenu\b|\bfill (?:in|out)|\bopen\b|\bclose\b|clipboard|\btype\b|\bapp\b|kholo|band karo|खोलो|बंद"),
    "file": re.compile(r"\bfiles?\b|\bfolders?\b|\bdocument|\bpdf\b|\brename\b|\borgani[sz]e\b|\bdownloads\b|\bresume\b|spreadsheet|\.docx?\b|\.xlsx?\b|\.txt\b|फ़?ाइल|फोल्डर"),
    "research": re.compile(r"\blatest\b|\bnews\b|\bresearch\b|\bcompare\b|\bfind out\b(?! (?:why|where|what is wrong|what's wrong))|\blook up\b|\bwho (?:is|was)\b|\bwhen (?:is|was|did)\b|\bprice of\b|\bwikipedia\b|\bsources?\b|\bonline\b|\bwebsite\b|https?://|खबर|समाचार"),
    "memory": re.compile(r"\bremember\b|\bforget\b|what do you know about me|\bmy (?:preference|notes?)|\bnotes?\b|yaad|याद|bhool"),
    "automation": re.compile(r"\bevery (?:day|morning|evening|night|hour|week|weekday|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d+ (?:minutes?|hours?))|\bschedule|\bremind|\bworkflow|\broutine\b|\bautomat|\bwhenever\b|\bwhen a new (?:file|pdf|image|photo|document)|\broz\b|\bhar din\b|हर दिन|रोज़"),
    "models": re.compile(r"\bmodels?\b|\bollama\b|\bprovider\b|\bapi key\b|\bquota\b|\bgemini\b|\blocal only\b|\bswitch to (?:local|cloud)"),
}  # fmt: skip


def choose_agent(text: str) -> tuple[str, bool]:
    """(agent, confident). Not confident means a small model may be asked instead."""
    low = text.lower()
    scores = {name: len(pattern.findall(low)) for name, pattern in _TOPICS.items()}
    if scores["security"]:
        scores["security"] += 2  # security questions about a project mention code words too
    if scores["automation"]:
        scores["automation"] += 2  # "every day at 9 open ..." names the action as well
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    if ranked[0][1] == 0:
        return "main", len(low.split()) < 14
    if ranked[0][1] == ranked[1][1]:
        return "main", False
    return ranked[0][0], ranked[0][1] >= 2 or ranked[1][1] == 0


def parse(text: str) -> Intent:
    language = detect_language(text)
    clean = normalize(text)
    if clean and not _NEGATED.search(clean) and len(clean) < 1200:
        # "open chrome and set volume to 20": only when every part is a command of its own.
        parts = [p for p in _SPLIT.split(clean) if p]
        if 1 < len(parts) <= 5:
            hits = [h for p in parts if (h := _match(p)) and isinstance(h[1], Step)]
            if len(hits) == len(parts):
                if all(h[1] == Step("system_status", {}) for h in hits):  # "cpu and memory": one look shows both
                    hits = hits[:1]
                return Intent("main", [_original_case(h[1], text) for h in hits], rule="+".join(h[0] for h in hits), language=language)
        if hit := _match(clean):
            name, result = hit
            if isinstance(result, Intent):
                result.rule, result.language = name, language
                return result
            return Intent("main", [_original_case(result, text)], rule=name, language=language)
    agent, sure = choose_agent(clean)
    return Intent(agent, language=language, confident=sure)


def _original_case(step: Step, text: str) -> Step:
    """Dictated text and memories keep the owner's own capital letters."""
    for key in ("text", "place", "query"):
        value = step.args.get(key)
        if isinstance(value, str):
            at = text.lower().find(value)
            if at >= 0:
                step.args[key] = text[at : at + len(value)]
    return step
