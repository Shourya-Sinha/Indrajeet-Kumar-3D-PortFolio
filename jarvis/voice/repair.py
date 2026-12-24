"""Corrects the spelling of spoken commands before the command rules see them.

Speech recognition writes short Hindi commands by sound: "सब कोछ बन्द करो", "स्प्रीन पर क्या है",
"Download Folder Holo". Words are compared by how they sound with the words commands are made of.
The result is used only when it is a complete known command, so ordinary sentences never change.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache

from ..agents.intent import FOLDERS, SPOKEN, Intent, parse

_COMMAND_WORDS = """
खोलो खोल बंद करो कर दो को पर में का की है क्या सब कुछ रोक रोको रुको रुक जाओ चुप बस स्टॉप आवाज़ वॉल्यूम प्रतिशत परसेंट कम ज़्यादा बढ़ाओ बढ़ा घटाओ म्यूट अनम्यूट
दस बीस तीस चालीस पचास साठ सत्तर अस्सी नब्बे सौ ब्राइटनेस चमक स्क्रीन स्क्रीनशॉट लो ले समझाओ पढ़ो देखो दिखाओ बताओ मेरी मेरा यह विंडो बटन क्लिक दबाओ दबा सेव कॉपी पेस्ट टाइप लिखो
गिट स्टेटस चेक टेस्ट चलाओ चला रन नीचे ऊपर स्क्रॉल फ़ोल्डर फ़ाइल समय टाइम कितने कितना कितनी बजे हैं आज तारीख दिन कौन सी सा कंप्यूटर सिस्टम हाल बैटरी रैम डिस्क लॉक शटडाउन
रीस्टार्ट सर्च गूगल याद रखना रखो शुरू चालू आवाज
""".split()
_LAST_WORDS = "करो खोलो दो रोको रुको चलाओ बताओ दिखाओ दबाओ लो लिखो पढ़ो देखो समझाओ है हैं बढ़ाओ घटाओ जाओ".split()
# Complete commands without a free part. Nothing critical belongs here: a sound-alike must never shut the computer down.
PHRASES = [p.strip() for p in """
सब कुछ बंद करो | सब रोक दो | सब बंद करो | रुक जाओ | रुको | टेस्ट चलाओ | गिट स्टेटस चेक करो | पावरशेल में गिट स्टेटस चेक करो | गिट स्टेटस दिखाओ | स्क्रीन पर क्या है | मेरी स्क्रीन पर क्या है |
स्क्रीनशॉट लो | वॉल्यूम कम करो | वॉल्यूम बढ़ाओ | आवाज़ कम करो | आवाज़ बढ़ाओ | म्यूट करो | विंडो बंद करो | विंडो मिनिमाइज़ करो | डाउनलोड फ़ोल्डर खोलो | डाउनलोड्स खोलो | कितने बजे हैं |
समय क्या है | आज क्या तारीख है | नीचे स्क्रॉल करो | ऊपर स्क्रॉल करो | बैटरी कितनी है | कंप्यूटर लॉक करो
""".replace("\n", " ").split("|")]
_NUMBERS = {"दस": 10, "बीस": 20, "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90, "सौ": 100}
# Sounds the recognizer mixes up are written with one letter: aspirated, voiced, retroflex and nasal variants.
_SAME = str.maketrans({
    "ख": "क", "ग": "क", "घ": "क", "छ": "च", "झ": "ज", "ट": "त", "ठ": "त", "थ": "त", "ड": "द", "ढ": "द", "ध": "द", "फ": "प", "भ": "ब", "व": "ब",
    "ण": "न", "म": "न", "\u0902": "न", "\u0901": "न", "ङ": "न", "ञ": "न", "श": "स", "ष": "स", "ळ": "ल", "य": "",
})  # fmt: skip
_NUKTA = "\u093c"  # the dot in ज़, फ़, ड़
_VOWELS = re.compile(r"[\u0903\u0904-\u0914\u093a-\u094d\u0950-\u0957\u0962\u0963\u200c\u200d]")
_LATIN = [(re.compile(p, re.I), r) for p, r in ((r"\b(?:khol[aeiou]*p?|k[hu]?olo|kulo|kholu|holo|hulu|colo|color|kolop)\.?$", "kholo"), (r"\b(?:karu|kero|caro|karoo|karro)\.?$", "karo"), (r"\b(?:bund|bandh|bant)\b", "band"))]


def sound_key(word: str) -> str:
    """How a Hindi word sounds, roughly: consonants only, similar ones merged."""
    word = unicodedata.normalize("NFD", word).replace("ज" + _NUKTA, "स").replace(_NUKTA, "")  # z sounds like s
    out = word.translate(_SAME)
    first = "अ" if "\u0904" <= word[:1] <= "\u0914" else ""
    out = _VOWELS.sub("", out)
    return first + re.sub(r"(.)\1+", r"\1", out)


@lru_cache(maxsize=1)
def _vocabulary() -> list[tuple[str, str]]:
    names = {w for phrase in (*SPOKEN, *FOLDERS) for w in phrase.split() if re.search(r"[\u0900-\u097f]", w)}
    return [(w, sound_key(w)) for w in dict.fromkeys([*_COMMAND_WORDS, *sorted(names)])]


def _similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _word(word: str, last: bool) -> str:
    if not re.search(r"[\u0900-\u097f]", word):
        return word
    if last and word == "तो":
        return "दो"
    known = [(w, sound_key(w)) for w in _LAST_WORDS] if last else _vocabulary()
    if any(word == w for w, _ in _vocabulary()) and not (last and sound_key(word) == "कर"):
        return word
    key = sound_key(word)
    scored = [(_similar(key, k) * 0.7 + _similar(word, w) * 0.3, w) for w, k in known if k == key or (len(key) >= 3 and len(k) >= 3 and _similar(key, k) >= 0.74)]
    return max(scored)[1] if scored else word


@lru_cache(maxsize=1)
def _phrases() -> list[tuple[str, str, float]]:
    """Each phrase with how it sounds and how close a text must come. Stopping is easier to say: a needless stop does no harm."""
    return [(p, sound_key(p.replace(" ", "")), 0.8 if parse(p).control == "stop" else 0.86) for p in PHRASES]


@lru_cache(maxsize=1)
def _names() -> list[tuple[str, str]]:
    return [(name, sound_key(name.replace(" ", ""))) for name in SPOKEN if re.search(r"[\u0900-\u097f]", name)]


def _name_before(text: str) -> str:
    """'विस, कोर, खोलो' -> 'वीएस कोड खोलो': the whole name is compared, not its single words. Closing needs a closer match."""
    match = re.fullmatch(r"(.{2,30}?)[\s,]*(?:को )?(खोलो|खोल दो|बंद करो|बंद कर दो)", text)
    if not match:
        return ""
    key = sound_key(re.sub(r"[\s,]+", "", match[1]))
    score, name = max((_similar(key, k), n) for n, k in _names())
    return f"{name} {match[2]}" if len(key) >= 2 and score >= (0.72 if match[2].startswith("खो") else 0.87) else ""


def candidates(text: str) -> list[str]:
    """Possible corrections, the safest first."""
    plain = re.sub(r"[।.!?,]+(?=\s|$)", "", text).strip()
    if not re.search(r"[\u0900-\u097f]", plain):
        for pattern, right in _LATIN:
            plain = pattern.sub(right, plain)
        return [re.sub(r"^(Open|Close|Start|Launch)(?=[A-Z][a-z])", r"\1 ", plain)]  # "OpenTask Manager"
    found = plain.split()
    fixed = " ".join(_word(w, i == len(found) - 1) for i, w in enumerate(found))
    fixed = re.sub(r"\b(" + "|".join(_NUMBERS) + r")(?= (?:प्रतिशत|परसेंट)|$)", lambda m: str(_NUMBERS[m[1]]), fixed)
    fixed = re.sub(r"(बटन पर) \S*ल\S*क (करो)$", r"\1 क्लिक \2", fixed)
    key = sound_key(plain.replace(" ", ""))
    score, phrase, enough = max((_similar(key, k), p, least) for p, k, least in _phrases())
    out = [fixed]
    everything = not phrase.startswith("सब") or sound_key(found[0]).startswith("सब")  # "ज़ूम बंद करो" sounds much like "सब बंद करो"
    if len(key) >= 4 and score >= enough and everything:
        out.insert(0, phrase)
    return [c for c in (*out, _name_before(fixed)) if c]


_ANY_NAME = ("", "close", "open", "click", "window named", "switch", "type")  # rules that accept any words as a name


def understood(text: str) -> tuple[str, Intent]:
    """The text to act on, and what it means. The original stands unless only a corrected one is a known command."""
    first = parse(text)
    if first.control or first.rule not in _ANY_NAME or first.rule == "type" or (first.steps and not re.search(r"[\u0900-\u097f]", str(first.steps[0].args))):
        return text, first
    for option in candidates(text):
        if option == text:
            continue
        second = parse(option)
        if any(step.tool == "power" for step in second.steps):
            continue  # a sound-alike never shuts the computer down
        if second.control or (second.steps and (second.rule not in _ANY_NAME or not re.search(r"[\u0900-\u097f]", str(second.steps[0].args)))):
            return option, second
    return text, first


def is_command(text: str) -> bool:
    """A complete known command. A name in Hindi letters that stayed unknown does not count: it was probably misheard."""
    intent = understood(text)[1]
    return bool(intent.control or (intent.steps and (intent.rule == "type" or intent.rule not in _ANY_NAME or not re.search(r"[\u0900-\u097f]", str(intent.steps[0].args)))))
