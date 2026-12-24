# Architecture

One Python process holds everything: the server, the agents, the tools and the data. The control panel is a web page that this process serves to browsers on the same computer. There is no second backend.

```mermaid
flowchart TB
  subgraph You
    P[Control panel] --- V[Voice]
  end
  P -->|HTTP + WebSocket, paired| API[api/]
  V --> O
  API --> O[agents/orchestrator]
  O -->|rules understood it| X
  O -->|everything else| A[agent loop]
  A <--> R[providers/router]
  R <--> L[Ollama] & C[cloud providers]
  A --> X[tools/executor]
  API -->|a control was pressed| X
  X --> E[security/permissions]
  E -->|ask| P
  X --> T[tools/*]
  T --> D[desktop] & F[files, terminal] & G[coding, seclab] & W[research, everyday] & M[memory, automation]
  X --> S[(SQLite: history, audit)]
```

## The path of a request

1. A request arrives as text, from the panel, the terminal, the voice service or a workflow. All of them call `Orchestrator.submit`.
2. `agents/intent.py` tries fixed rules in three languages. "Volume 30" becomes a tool call in about a millisecond, without a model.
3. Otherwise rules, or a small model when they are unsure, pick one of the specialist agents. Each has a short prompt and at most about 20 tools, so that a small local model can cope.
4. `agents/loop.py` lets the model and the tools take turns until there is an answer, within limits: 40 model steps, 60 tool calls and 15 minutes per request, delegated agents included.
5. Every tool call goes through `ToolExecutor.execute`. There is no other way to a tool:
   - the arguments are validated,
   - the tool's `assess` function works out level, target and effects from the arguments and the present state,
   - `PermissionEngine.decide` allows, asks or refuses,
   - after an approval the call is assessed again; if the target changed, it ends there,
   - the handler runs with a time limit and can be cancelled,
   - the result is masked, recorded and published.
6. The answer goes to the panel piece by piece, and to the voice if you spoke.

## Folders

| Folder | Contents |
|---|---|
| `jarvis/runtime.py` | `Jarvis`: creates and owns every part |
| `jarvis/cli.py` | The command `jarvis` |
| `jarvis/api/` | Server, pairing, routes, live connection |
| `jarvis/agents/` | Rules, agents, loop, orchestrator |
| `jarvis/providers/` | One adapter per protocol (Ollama, OpenAI, Anthropic, Gemini), router, model management |
| `jarvis/tools/` | All tools, one module per area; `executor.py` |
| `jarvis/security/` | Permissions, paths, commands, addresses, outside content |
| `jarvis/desktop/` | Mouse, keyboard, windows. `service.py` holds the checks, `windows.py` the Windows part. |
| `jarvis/voice/` | Microphone, wake word, recognition, speaking |
| `jarvis/coding/`, `jarvis/seclab/` | Projects, changes, tests, Git; scanners and findings |
| `jarvis/research/` | Web search, page reader, JARVIS's own browser |
| `jarvis/memory/`, `jarvis/automation/` | Memories, notes, backup; workflows and reminders |
| `jarvis/core/` | Database, events, audit log, processes, measurements, emergency stop |
| `jarvis/config/`, `jarvis/data/` | Settings, credentials; lists of providers, scanners, voices, programs |
| `ui/` | The panel: React and TypeScript, built into `jarvis/web/` |

## Decisions

| Question | Choice | Reason |
|---|---|---|
| Desktop control | Win32 calls, SendInput and UI Automation. No PyAutoGUI. | UI Automation knows controls by name and can say whether one is still there. Clicking on pictures or fixed positions cannot. |
| Programs without readable controls | Text recognition built into Windows | Nothing to install, works offline, knows Hindi if the language is installed |
| Browser | Playwright with the installed Edge or Chrome and a profile of its own | No second browser to download, and your own profile stays untouched |
| Speech recognition | faster-whisper on the computer | Understands Hindi and runs without a graphics card |
| Wake word | openWakeWord, or speech recognition for words of your own | Small and local |
| Voices | Windows voices, Piper as an extra | Piper is GPL, so it is a choice of its own |
| Data | SQLite with full-text search; optional embeddings | One file, no server, fast enough for one person |
| Panel | Web page instead of a desktop program | The same page works in a window of its own and in any browser, without a second framework |
| Child processes | Started without credentials in their environment, stopped with their whole tree | A command an agent runs must not find your keys |

## Rules for changes

- A new tool belongs into the module of its area in `jarvis/tools/`. It declares its ID, name, description, arguments, level, time limit and availability, and an `assess` function when the level depends on the arguments. `tools()` of the module lists it; nothing else has to be registered.
- Names of models, providers, addresses and scanners belong into `jarvis/data/` or the settings, never into code.
- Text from outside gets `untrusted=...` in the `ToolResult`, content of the owner `private=...`. The rules for hidden orders and for cloud models depend on it.
- Settings carry a version. A change of their shape needs a step in `MIGRATIONS` (`config/settings.py`), a change of the database one in `core/db.py`.
- `desktop.run(...)` is the only way to the desktop: one thread, one time limit, one stop signal.
- Whatever a control in the panel does goes through `/api/tools/<id>`, so it takes the same path as an agent's call.

## Ideas from other projects

The [reference project](https://github.com/EricTechPro/jarvis) (AGPL-3.0) was read, not copied. Taken from it as ideas: one safety module with a test for each rule, a list of programs that are off limits, risky actions switched off at first, and diagnostics without names and keys. Phrases and everyday commands follow the owner's earlier [Python_Jarvis](https://github.com/Shourya-Sinha/Python_Jarvis); its code was not used.
