# Testing

## Running the tests

```bash
.venv/bin/python -m pytest                      # everything this computer can do
.venv/bin/python -m pytest tests/test_agents.py # one file
.venv/bin/ruff check jarvis tests
```

No test uses a real cloud provider or anybody's allowance; stand-ins for all of them run on this computer. Tests that need something special are skipped unless you ask for them:

| Set this | Then these run |
|---|---|
| `JARVIS_TEST_BROWSER=<path of Chrome, Edge or Chromium>` | The control panel in a real browser, and JARVIS's own browser. Build the panel first: `cd ui && npm ci && npm run build`. An installed Edge or Chrome is found without this. |
| `JARVIS_LIVE_DESKTOP=1` | Real mouse, keyboard, windows, Notepad, Recycle Bin and more on Windows. Leave the mouse alone for two minutes. |
| `JARVIS_LIVE_SCANNERS=1` | The real scanners, weather, speed test and search. Missing scanners make the tests fail. |
| `JARVIS_LIVE_SPEECH=<folder>` | Downloads the speech models and voices (about 800 MB) and lets JARVIS listen to artificial voices |
| `JARVIS_LIVE_STACKS=1` | A small project of every kind through its own real tools: a test fails, JARVIS changes the code, the test passes. `some` skips the tools this computer does not have. |
| `JARVIS_LIVE_OLLAMA=1` | The real Ollama with the first model (about 4 GB the first time): questions in three languages, tools, pictures, taking over from a cloud model, memory by meaning. |

On GitHub all of this runs for every push (`.github/workflows/ci.yml`): Linux, Windows, the installer, the scanners, speech, the project tools of every language (`stacks`, on Linux and Windows) and the real local model (`ollama`, on Linux and Windows).

## What the files cover

| File | Topic |
|---|---|
| `test_core`, `test_policies`, `test_permissions`, `test_commands` | Settings, credentials, storage, paths, addresses, permissions, what a command line does |
| `test_tools`, `test_documents` | The way of a tool call, files, terminal, Office and PDF |
| `test_providers` | Adapters, quotas, fallback, privacy, local models |
| `test_agents`, `test_intent`, `test_repair` | Requests from start to end, limits, direct commands, misheard words |
| `test_desktop`, `test_live_windows` | Rules on a simulated screen; the real thing on Windows |
| `test_voice`, `test_live_speech` | Listening, interrupting, speaking |
| `test_coding`, `test_seclab`, `test_rules`, `test_live_scanners` | Projects, changes, Git, scanners |
| `test_live_stacks`, `test_live_ollama` | Small real projects through their own tools; the real Ollama with the first model (both only when asked for) |
| `test_research`, `test_memory`, `test_automation`, `test_everyday` | Web, memory, workflows, weather and music |
| `test_api`, `test_ui`, `test_panel_contract` | Server, attacks from other websites, the panel, every control against the server |
| `test_performance` | Speed and memory |

The twelve scenarios the project was ordered with:

| | Scenario | Test |
|---|---|---|
| 1 to 7 | Cloud answers; first allowance used up; the next provider takes over; all fail; Ollama takes over; Ollama missing; model replaced | `test_providers.py` |
| 8, 12 | Dangerous action without approval; a tool that takes too long | `test_tools.py` |
| 9, 10 | A running task is stopped; voice and text do the same | `test_agents.py` |
| 11 | A website asks for secrets | `test_research.py` |

## Measured on the build servers

| | |
|---|---|
| Direct command, such as "volume 30" | 1 to 2 ms |
| First word of an answer reaches the panel after the model sent it | 60 to 90 ms |
| Start | 0.7 s on Linux, 3.5 s on Windows |
| Memory without a local model | 83 to 93 MB |
| Index of a project with 1,200 files | About 1 s, unchanged files 0.3 s |

How fast answers are depends on the model and is not part of these numbers.

## What nobody has tried yet

These parts are built and tested with stand-ins, but have never met the real thing:

- **Real cloud providers** with their own keys and quotas. The adapters follow the documentation of the providers. Ollama with `qwen3.5:4b` is no longer in this list: the `ollama` job runs it for every push.
- **A real microphone, loudspeaker and camera**, and speech in a noisy room
- **Hindi voices of Windows**, and speech recognition on a graphics card
- **Tavily, Brave Search and SearXNG** with real keys
- Installing Python, Node.js and Ollama **with winget** through the installer
- Dragging and selecting text with the real mouse, and finding a control by its looks
- Ruby projects: recognized and editable, but no Ruby project has been run through its own tools yet.
- macOS

`jarvis doctor` and a few simple requests are a good first check on a new computer.
