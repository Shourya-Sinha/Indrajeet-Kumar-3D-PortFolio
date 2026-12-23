"""Spoken commands as Whisper really wrote them (recorded in CI with synthetic Hindi voices)."""

import pytest

from jarvis.agents.intent import parse
from jarvis.voice.listen import loops
from jarvis.voice.repair import PHRASES, understood


@pytest.mark.parametrize("heard, tool, args", [
    ("क्रों खोलो।", "app_open", {"name": "chrome"}), ("Chrome Kholop", "app_open", {"name": "chrome"}), ("विस, कोर, खोलो।", "app_open", {"name": "vs code"}),
    ("आवाज तीस प्रतिषत करो।", "volume", {"action": "set", "level": 30}), ("आवास तीस प्रतषट करू", "volume", {"action": "set", "level": 30}), ("वलूम कम करो", "volume", {"action": "down"}),
    ("डाउनलोड खोल्डर खोलो।", "path_open", {"path": "~/Downloads"}), ("Download Folder Holo", "path_open", {"path": "~/Downloads"}), ("download folder color", "path_open", {"path": "~/Downloads"}),
    ("सईव बतन पर क्लिक करो।", "ui_click", {"name": "save"}), ("सेव बटन पर लेक करो", "ui_click", {"name": "save"}), ("टेस्चलो।", "project_test", {}),
    ("पाबर्शें में गिट स्तीतस चेख करो।", "terminal_run", {"command": "git status"}), ("स्प्रीन पर क्या है?", "screen_look", None), ("Open VS Code.", "app_open", {"name": "vs code"}),
    ("OpenTask Manager", "app_open", {"name": "task manager"}), ("Open File Explorer", "app_open", {"name": "file explorer"}),
])  # fmt: skip
def test_misheard_commands(heard, tool, args):
    _, intent = understood(heard)
    assert [s.tool for s in intent.steps] == [tool] and (args is None or intent.steps[0].args == args)


@pytest.mark.parametrize("heard", ["सब कुछ बंद करो।", "सब कोछ बन्द करो", "सब कुष बन्द करो", "सब रोग तो", "Stop everything."])
def test_stopping_everything_is_recognized_however_it_is_written(heard):
    assert understood(heard)[1].control == "stop"


@pytest.mark.parametrize("text", ["कर दिल्ली में मोसम कैसा रहेगा?", "सलमान को बुलाओ", "मुझे एक कविता सुनाओ", "मेरी जावा प्रोजेक्त में बग ढूंढो", "What is the capital of France?", "The colour of the folder is red", "explain this function"])
def test_ordinary_sentences_are_left_alone(text):
    meant, intent = understood(text)
    assert meant == text and not intent.steps and not intent.control


def test_a_correct_command_is_never_changed():
    for text in ("close spotify", "open blender", "स्लैक बंद करो", "volume 20", "click the Save button"):
        assert understood(text) == (text, parse(text))


def test_every_phrase_is_a_command_and_none_is_critical():
    for phrase in PHRASES:
        intent = parse(phrase)
        assert intent.steps or intent.control, phrase
        assert all(s.tool != "power" for s in intent.steps)


def test_loops():
    assert loops("Chrome, " * 9) and loops("करो करो करो करो") and not loops("very very good") and not loops("")
