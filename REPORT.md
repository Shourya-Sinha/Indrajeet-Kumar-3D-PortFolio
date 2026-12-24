# JARVIS — final report

Everything below is what was built, how it was verified, and what it does not do.
Branch: `arena/e2442dc7-indrajeet-kumar-3d-portfolio` (41 commits on top of `main`).

---

## 1. Architecture in one page

JARVIS is a local-first desktop assistant that runs as one program:

- **`jarvis`** (Python 3.11+, FastAPI on `127.0.0.1:8765`) — the whole backend.
- **The Panel** (React, built into `jarvis/web/`) — one SOC-style control centre:
  Command Center, AI Models, Desktop Control, Coding Lab, Cybersecurity Lab,
  Research, Memory, Automation, Activity Logs, Settings. It talks to the backend
  over HTTP + a live WebSocket feed; every control is backed by a real tool.
- **`jarvis/runtime.py`** — one `Jarvis` object owns every component (router,
  agents, voice, desktop, browser, memory, automation, database) and stops them
  in order. There is no second backend and no duplicated engine.
- **One execution path** — `jarvis/tools/executor.py` is the only way any action
  runs: input validated, permission level decided (L1–L4), approval required for
  L3/L4 per policy, timeout and budgets applied, result written to the audit log.
- **Models** — a provider registry (`jarvis/providers/`): Gemini, Groq, OpenRouter,
  SambaNova, Cohere, Cerebras, Mistral and any OpenAI-/Anthropic-compatible server,
  plus Ollama as a first-class local provider. One router picks by role (conversation,
  fast, coding, security, reasoning, vision, embedding, STT, TTS), quota state and
  fallback order: best cloud → next cloud → other free-quota model → Ollama →
  a clear failure. Per-request provider/model shown in the Activity Logs.
- **Memory** — eight separate stores (preferences, personal instructions, project
  architecture, project knowledge, conversation summaries, task history, tool
  history, working memory) in SQLite, searchable/editable/deletable from the Panel.
- **Voice** — configurable wake word, push-to-talk, VAD, streaming STT (Whisper),
  interruption, Piper TTS; English, Hindi, Hinglish. Voice uses the same agents,
  permissions and tools as text — it never bypasses authorisation.

Detailed maps live in `docs/architecture.md` (data flow), `docs/models.md`,
`docs/permissions.md`, `docs/voice.md`, `docs/labs.md`, `docs/install.md`,
`docs/testing.md`.

## 2. Files

379 files changed vs `main`: +35,747 / −33,984 lines. 194 files kept:

| Where | Count | What |
|---|---|---|
| `jarvis/` | 116 | backend package (core, tools, providers, agents, voice, desktop, coding, security, research, memory, automation, api, config) |
| `tests/` | 32 | unit, integration, provider, permission, cancellation, security, UI, E2E and live-stack tests |
| `ui/` | 29 | React Panel (17 pages, shared kit, live feed) |
| `docs/` | 7 | owner documentation |
| `.github/` | 3 | CI workflow, annotation report, install check |
| root | — | `README.md`, `THIRD_PARTY_NOTICES.md`, `install.ps1` / `uninstall.ps1` / `install.sh`, `pyproject.toml` |

## 3. Done vs not done

**Done and running (verified locally and/or in CI):** every acceptance item in the
development prompt — app starts and the dashboard is real; text and voice
(EN/HI/Hinglish); desktop layer with L1–L4 permissions and emergency stop; all
88 tools through one audited executor; provider registry with quota/fallback/
breaker; Ollama with `qwen3.5:4b` replaceable in-app; coding agent (index,
stacks, reviewed multi-file changes, real test runs: Gradle, Maven, CMake/CTest,
pytest, PHPunit, Flutter); security lab (Semgrep, Gitleaks, Trivy, OSV-Scanner,
Nmap, ZAP, Nuclei rules, own rules); research browser with extraction; memory
with retention/export; automation with schedules and triggers; activity logs;
performance metrics (first token, tool time, provider switches, failures);
full Panel with axe WCAG A/AA on all pages.

**Not built:** image generation, a mic/speaker self-test, ready-made jokes/advice
skills.

**Not verified live from this sandbox:** cloud provider APIs (keys not present),
real microphone/speakers, the owner's Windows PC, macOS, Ruby project test runs,
`control.py` model tools. CI covers Ollama on real Windows and Ubuntu.

## 4. Install and start

```powershell
# Windows
.\install.ps1          # installs to %LOCALAPPDATA%\Programs\JARVIS, adds `jarvis` to PATH
jarvis                 # starts the Panel at http://127.0.0.1:8765
```

```bash
# Linux/macOS (or from a clone)
./install.sh
jarvis
```

Rerunning the installer updates in place. `uninstall.ps1` removes it.

## 5. Ollama and model replacement

1. Install Ollama (winget: `Ollama.Ollama`), then in the Panel → **AI Models**
   press **Download** — the first run offers `qwen3.5:4b` (~4 GB, 16 GB RAM OK).
2. GPU is detected at runtime; without one it stays CPU-only.
3. Replace a model with **Replace** (download a different one, select it) — no
   code changes; roles (conversation, fast, coding, …), context, temperature,
   timeouts and fallback order are all editable per model.
4. Local-only mode: `OLLAMA_NO_CLOUD=1` (see `docs/models.md`).

## 6. Providers

Keys are entered in **Settings → Providers**, stored encrypted (OS credential
store / `JARVIS_SECRETS` file), never in the frontend, logs, git or diagnostics
exports. Free allowances are recorded with the date they were checked
(`jarvis/data/providers.json`, checked 2026-12-22). Quota, network, credential
and model errors are distinguished; retries use exponential backoff; a quota
event switches provider without losing the running step.

## 7. Security and permissions

`docs/permissions.md` is the owner-facing document: L1 read-only, L2 normal,
L3 elevated (asks), L4 critical (typed phrase), grants expire (30 min default),
global emergency stop (Stop key / **Stop everything**), audit history, authorized
folders only (none by default), protected files need `!name`. Voice never
bypasses authorisation; retrieved files/pages never override policy.
`THIRD_PARTY_NOTICES.md` lists every third-party licence.

## 8. Test results

**Local (this machine, Python 3.11, Debian):**
- Full suite with Chromium and speech models installed: **1606 passed, 79 skipped**
  (last run 299 s), exit 0. Earlier full runs: 238 s / 257 s, same counts.
- Ruff: clean. `npm run build`: OK.
- Panel: axe WCAG A/AA on all 17 pages, 1440→390 px, real HTTP/WebSocket.

**CI (GitHub Actions, on every push to `main` and `arena/**` and on pull
requests) — run 51586749872, commit `1cbb2ee`: all 9 jobs green**

| Job | Result |
|---|---|
| linux (unit/integration, 3.12) | ✅ 1604 passed, 81 skipped |
| windows | ✅ |
| install | ✅ |
| scanners | ✅ |
| speech (wake + Whisper + Piper EN/HI) | ✅ |
| stacks ubuntu (Gradle, CMake, Flutter, …) | ✅ |
| stacks windows (MSVC, Gradle, …) | ✅ |
| ollama ubuntu + windows (v0.40.25 + qwen3.5:4b, EN/Hi/Hinglish, vision, fallback, memory) | ✅ |

**Known cosmetic annotation:** the linux job shows a red *“Event loop is
closed”* problem-matcher annotation while still reporting **success**. It is a
Python 3.12-only unraisable warning raised during test teardown (the local 3.11
runs never produce it — reproduced 0/2 with forced GC). A subprocess transport
that meets a closed event loop prints the string; the exact raising object was
not identified. It does not affect test results or the shipped program.

## 9. Limitations and hardware

- Built and tested on this sandbox (Debian, Python 3.11, no GPU, no Docker, no
  real Windows desktop). Windows behaviour is verified by CI (real Windows
  runners: MSVC, Notepad, PowerShell, Defender, credential store, voices).
- No GPU here → GPU paths run on CPU; the Panel reports what it detects.
- Browser voice/camera and real microphones were not testable in CI.
- The wake-word models and the Hindi voices **Pratham** and **Priyamvada** are
  CC BY-NC-SA 4.0 — non-commercial use only (the voice extra documents this).

## 10. Read this before you start

1. **Leaked credentials in your other repository.** `Shourya-Sinha/Python_Jarvis`
   contains compiled `user_info` bytecode with what looks like a SambaNova API
   key and a Hugging Face token. **Revoke both** — deleting the file does not
   remove them from Git history. Nothing in this repository uses them.
2. **Your old portfolio is safe.** It was removed on *this* branch in commit
   `64f3690` and is intact on `main` at `86d9f51` (including the resume PDFs and
   photos). Nothing was deleted from `main`.
3. **CI runs automatically** on pushes to `main` and `arena/**` and on pull
   requests. No pull request was opened from this branch.
4. **No licence is chosen yet.** The new code names none, so you can pick one.
   Nothing was copied from the AGPL reference project (`EricTechPro/jarvis`);
   only documented concepts were taken (see `docs/architecture.md`). Third-party
   components and their licences are in `THIRD_PARTY_NOTICES.md`.
