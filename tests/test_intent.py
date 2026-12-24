"""Commands understood without a model, and sentences that must not trigger one."""

import pytest

from jarvis.agents.intent import detect_language, parse


def steps(text):
    return [(s.tool, s.args) for s in parse(text).steps]


def test_a_reminder_of_only_a_time_needs_no_model():
    from datetime import datetime

    intent = parse("Remind me in 20 minutes")
    assert intent.rule == "reminder" and intent.confident  # a direct command, no model asked
    (tool, args), = steps("Remind me in 20 minutes")
    assert tool == "reminder_set" and args["text"] == "Reminder" and datetime.fromisoformat(args["when"]) > datetime.now()


@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        ("Open VS Code", "app_open", {"name": "vs code"}),
        ("Hey Jarvis, please open vs code.", "app_open", {"name": "vs code"}),
        ("VS Code kholo", "app_open", {"name": "vs code"}),
        ("jarvis chrome open karo", "app_open", {"name": "chrome"}),
        ("वीएस कोड खोलो", "app_open", {"name": "vs code"}),
        ("नोटपैड खोल दो", "app_open", {"name": "notepad"}),
        ("could you launch the calculator app for me", "app_open", {"name": "calculator"}),
        ("open youtube", "web_open", {"url": "https://www.youtube.com"}),
        ("open example.org", "web_open", {"url": "https://example.org"}),
        ("open my downloads folder", "path_open", {"path": "~/Downloads"}),
        ("close notepad", "window_control", {"action": "close", "window": "notepad"}),
        ("chrome band karo", "window_control", {"action": "close", "window": "chrome"}),
        ("क्रोम बंद करो", "window_control", {"action": "close", "window": "chrome"}),
        ("switch to chrome", "window_control", {"action": "focus", "window": "chrome"}),
        ("minimize this window", "window_control", {"action": "minimize"}),
        ("maximize notepad", "window_control", {"action": "maximize", "window": "notepad"}),
        ("Click the Save button", "ui_click", {"name": "save"}),
        ("double click on recycle bin", "ui_click", {"name": "recycle bin", "kind": "double"}),
        ("save button dabao", "ui_click", {"name": "save"}),
        ("set volume to 40", "volume", {"action": "set", "level": 40}),
        ("volume 30 percent karo", "volume", {"action": "set", "level": 30}),
        ("awaaz badhao", "volume", {"action": "up"}),
        ("आवाज़ कम करो", "volume", {"action": "down"}),
        ("mute", "volume", {"action": "mute"}),
        ("brightness 60%", "brightness", {"level": 60}),
        ("lock the screen", "screen_lock", {}),
        ("shut down the computer", "power", {"action": "shutdown"}),
        ("laptop restart karo", "power", {"action": "restart"}),
        ("cancel shutdown", "power", {"action": "cancel"}),
        ("battery kitni hai", "system_status", {"only": "battery"}),
        ("what is my cpu usage", "system_status", {}),
        ("how much memory is free", "system_status", {}),
        ("what time is it?", "clock", {}),
        ("aaj kya date hai", "clock", {}),
        ("Summarize the current screen", "screen_look", {"question": "Summarize what is on the screen."}),
        ("What is on my screen?", "screen_look", {"question": "Summarize what is on the screen."}),
        ("take a screenshot", "screen_capture", {}),
        ("scroll down", "scroll", {"direction": "down"}),
        ("press ctrl + s", "press_keys", {"keys": "ctrl+s"}),
        ("press enter", "press_keys", {"keys": "enter"}),
        ("copy this", "press_keys", {"keys": "ctrl+c"}),
        ("type Hello World", "type_text", {"text": "Hello World"}),
        ("find my resume", "file_search", {"query": "resume"}), ("CPU aur memory kitni use ho rahi hai", "system_status", {}), ("ram kitni use ho rahi hai?", "system_status", {}), ("सीपीयू और रैम कितनी यूज़ हो रही है", "system_status", {}), ("Scan this project", "code_scan", {}), ("run a security scan on my project", "code_scan", {}), ("Undo the last file change", "file_undo", {}), ("What's on my clipboard?", "clipboard", {"action": "read"}), ("clipboard mein kya hai", "clipboard", {"action": "read"}), ("is project ko scan karo", "code_scan", {}), ("Check this computer for signs of an attack", "events_check", {"hours": 72}), ("kya mera computer hack hua hai", "events_check", {"hours": 72}),
        ("find files containing budget 2026", "file_search", {"query": "budget 2026", "where": "content"}), ("Which file has the word landlord in it?", "file_search", {"query": "landlord", "where": "content"}),
        ("search in my documents for \"income tax\"", "file_search", {"query": "income tax", "where": "content"}), ("kis file mein budget likha hai", "file_search", {"query": "budget", "where": "content"}),
        ("files mein landlord dhundo", "file_search", {"query": "landlord", "where": "content"}), ("किस फ़ाइल में बजट लिखा है", "file_search", {"query": "बजट", "where": "content"}), ("फाइलों में बजट खोजो", "file_search", {"query": "बजट", "where": "content"}),
        ("google spring boot jwt tutorial", "web_open", {"url": "https://www.google.com/search?q=spring+boot+jwt+tutorial"}), ("search the web for spring boot jwt", "web_search", {"query": "spring boot jwt"}), ("search online for bihar weather", "web_search", {"query": "bihar weather"}), ("search on google for taj mahal timing", "web_search", {"query": "taj mahal timing"}),
        ("youtube par arijit singh chalao", "play_music", {"query": "arijit singh"}),
        ("search arijit singh on youtube", "web_open", {"url": "https://www.youtube.com/results?search_query=arijit+singh"}),
        ("Remember that my exam is on Friday", "memory_save", {"text": "my exam is on Friday", "kind": "fact"}),
        ("yaad rakhna ki mujhe chai pasand hai", "memory_save", {"text": "mujhe chai pasand hai", "kind": "preference"}),
        ("Check the Git status in PowerShell", "terminal_run", {"command": "git status"}),
        ("Run the tests", "project_test", {}),
        ("tests chalao", "project_test", {}),
    ],
)  # fmt: skip
def test_direct_commands(text, tool, args):
    assert steps(text) == [(tool, args)]


@pytest.mark.parametrize("text", ["stop", "Stop everything", "ruk jao", "रुको", "sab band karo", "cancel", "jarvis stop", "bas"])
def test_stop(text):
    assert parse(text).control == "stop"


def test_emergency_stop_and_quiet():
    assert parse("emergency stop").control == "estop" and parse("chup ho jao").control == "quiet"


def test_several_commands_in_one_sentence():
    assert [t for t, _ in steps("open vs code and run the tests")] == ["app_open", "project_test"]
    assert [t for t, _ in steps("chrome kholo aur volume 20 karo")] == ["app_open", "volume"]


@pytest.mark.parametrize(
    "text",
    [
        "how do I open a file in python", "don't open chrome", "chrome mat kholo", "what happens if I shut down the computer during an update", "write a function that sorts a list",
        "open the project and fix the login bug", "should I close chrome to save memory?", "explain how to click a button with selenium", "remember when we talked about java",
        "type a letter to my landlord", "close the issue about login", "switch to the local model", "run a security scan on my website", "start a new conversation",
        "delete everything in downloads", "क्रोम मत खोलो",
    ],
)  # fmt: skip
def test_not_a_direct_command(text):
    intent = parse(text)
    assert not intent.steps and not intent.control, (intent.rule, intent.steps)


@pytest.mark.parametrize(
    ("text", "agent"),
    [
        ("Search my Java project for authentication bugs", "security"),
        ("scan this repository for vulnerabilities", "security"),
        ("scan my website for problems", "security"),
        ("find out why the discount test fails and fix it", "coding"),
        ("find out when the next train to Gaya leaves", "research"),
        ("refactor the login function and add unit tests", "coding"),
        ("explain this stack trace from my spring boot api", "coding"),
        ("what is the latest news about ISRO", "research"),
        ("every day at 9 open vs code and chrome", "automation"),
        ("rename all the files in this folder", "file"),
        ("forget what I said about my address", "memory"),
        ("which ollama model is being used", "models"),
        ("tell me a joke", "main"),
    ],
)
def test_agent_choice(text, agent):
    assert parse(text).agent == agent


@pytest.mark.parametrize(
    ("text", "language"),
    [("open vs code", "en"), ("vs code kholo", "hinglish"), ("मेरा कंप्यूटर बंद करो", "hi"), ("mujhe java sikhao", "hinglish"), ("the par value of a bond is fixed", "en"), ("mera project kaisa hai", "hinglish")],
)
def test_language(text, language):
    assert detect_language(text) == language


@pytest.mark.parametrize("text", ["never mind", "Nevermind.", "never mind!"])
def test_never_mind_stops_the_task(text):
    assert parse(text).control == "stop"
