"""Spoken commands as Whisper really wrote them (recorded in CI with synthetic Hindi voices)."""

import numpy as np
import pytest

from jarvis.agents.intent import SPOKEN, parse
from jarvis.voice.listen import LocalStt, loops
from jarvis.voice.repair import PHRASES, is_command, understood


@pytest.mark.parametrize("heard, tool, args", [
    ("क्रों खोलो।", "app_open", {"name": "chrome"}), ("Chrome Kholop", "app_open", {"name": "chrome"}), ("विस, कोर, खोलो।", "app_open", {"name": "vs code"}),
    ("आवाज तीस प्रतिषत करो।", "volume", {"action": "set", "level": 30}), ("आवास तीस प्रतषट करू", "volume", {"action": "set", "level": 30}), ("वलूम कम करो", "volume", {"action": "down"}),
    ("डाउनलोड खोल्डर खोलो।", "path_open", {"path": "~/Downloads"}), ("Download Folder Holo", "path_open", {"path": "~/Downloads"}), ("download folder color", "path_open", {"path": "~/Downloads"}),
    ("सईव बतन पर क्लिक करो।", "ui_click", {"name": "save"}), ("सेव बटन पर लेक करो", "ui_click", {"name": "save"}), ("टेस्चलो।", "project_test", {}),
    ("पाबर्शें में गिट स्तीतस चेख करो।", "terminal_run", {"command": "git status"}), ("स्प्रीन पर क्या है?", "screen_look", None), ("Open VS Code.", "app_open", {"name": "vs code"}),
    ("OpenTask Manager", "app_open", {"name": "task manager"}), ("Check Git status and PowerShell", "terminal_run", {"command": "git status"}), ("Open File Explorer", "app_open", {"name": "file explorer"}),
])  # fmt: skip
def test_misheard_commands(heard, tool, args):
    _, intent = understood(heard)
    assert [s.tool for s in intent.steps] == [tool] and (args is None or intent.steps[0].args == args)


@pytest.mark.parametrize("heard", ["सब कुछ बंद करो।", "सब कोछ बन्द करो", "सब कुष बन्द करो", "सब रोग तो", "सब जोग डो।", "Stop everything."])
def test_stopping_everything_is_recognized_however_it_is_written(heard):
    assert understood(heard)[1].control == "stop"


@pytest.mark.parametrize("text", ["कर दिल्ली में मोसम कैसा रहेगा?", "सलमान को बुलाओ", "मुझे एक कविता सुनाओ", "सब ठीक है", "सब जोड़ दो", "सब लोग कहाँ हैं", "मेरी जावा प्रोजेक्त में बग ढूंढो", "What is the capital of France?", "The colour of the folder is red", "explain this function"])
def test_ordinary_sentences_are_left_alone(text):
    meant, intent = understood(text)
    assert meant == text and not intent.steps and not intent.control


def test_a_correct_command_is_never_changed():
    for text in ("close spotify", "open blender", "स्लैक बंद करो", "volume 20", "click the Save button"):
        assert understood(text) == (text, parse(text))


@pytest.mark.parametrize("text", ["ज़ूम बंद करो", "स्लैक बंद करो", "स्पॉटिफ़ाई बंद करो", "म्यूज़िक बंद करो", "कैमरा बंद करो", "कैमरे को बंद करो", "लाइट बंद करो", "कमरा बंद करो", "कम्प्यूटर को बांध करो"])
def test_closing_one_thing_never_stops_or_shuts_down_everything(text):
    intent = understood(text)[1]
    assert not intent.control and not any(s.tool == "power" for s in intent.steps)


def test_programs_named_in_hindi_script_open_the_right_one():
    for name, program in SPOKEN.items():
        if not name.isascii():
            assert understood(f"{name} खोलो")[1].steps == parse(f"open {program}").steps, name
    assert not understood("प्रोंखोलो।")[1].steps  # was "क्रोम खोलो". Nothing is better than the wrong program.


def test_every_phrase_is_a_command_and_none_is_critical():
    for phrase in PHRASES:
        intent = parse(phrase)
        assert intent.steps or intent.control, phrase
        assert all(s.tool != "power" for s in intent.steps)


@pytest.mark.parametrize("english, readings, wanted", [
    # (how sure Whisper is that it was English, both readings with their confidence, the text to use). Measured values.
    (0.94, {"en": ("Open VS Code", -0.12)}, "Open VS Code"),
    (0.40, {"en": ("Open VS Code", -0.60), "hi": ("अपन दीस कोड", -0.45)}, "Open VS Code"),
    (0.38, {"en": ("Volume Up", -0.65), "hi": ("बालुम अप", -0.62)}, "Volume Up"),
    (0.09, {"en": ("Open Eclipse", -0.36), "hi": ("अपने ख्लिएड", -0.59)}, "Open Eclipse"),
    (0.01, {"hi": ("क्रोम खोलो", -0.30)}, "क्रोम खोलो"),
    (0.30, {"en": ("Chromecolo", -0.40), "hi": ("क्रोम खोलो।", -0.60)}, "क्रोम खोलो।"),
    (0.60, {"en": ("Run the tests", -0.17), "hi": ("रोक दो।", -0.67)}, "Run the tests"),  # both are commands: the clearer one
    (0.60, {"en": ("The weather is nice today", -0.10), "hi": ("रोक दो।", -0.67)}, "The weather is nice today"),  # much less likely, so it does not count
    (0.40, {"en": ("Call Delhi", -0.90), "hi": ("कल दिल्ली में", -0.40)}, "कल दिल्ली में"),
])  # fmt: skip
def test_the_language_that_makes_sense(english, readings, wanted):
    stt, asked = object.__new__(LocalStt), []
    stt._model = type("Model", (), {"frames": 0, "detect_language": lambda self, audio: ("", 0, [("en", english), ("bn", 1 - english)])})()
    stt._decode = lambda audio, language, draft: (asked.append(language), readings[language])[1]
    heard = stt.transcribe(np.full(32000, 9000, np.int16), known=is_command)
    assert heard.text == wanted and heard.language == ("en" if wanted.isascii() else "hi")
    assert sorted(asked) == sorted(readings)  # the second reading costs time, so it is only made when it can help


def test_loops():
    assert loops("Chrome, " * 9) and loops("करो करो करो करो") and not loops("very very good") and not loops("")
