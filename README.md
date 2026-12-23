# JARVIS

A private assistant for one owner. It works on your own Windows computer, takes requests by voice or text in English, Hindi and Hinglish, and does real work: it opens programs, finds and changes files, runs commands, fixes code, scans for security problems, searches the web and remembers what you tell it.

- **It runs on your computer.** Memory, conversations, settings and logs stay there. A local model (Ollama) works without any account. Cloud models are optional.
- **It asks before anything risky.** Reading runs at once. Changing files, running programs and installing things ask first. Deleting, shutting down and the like need a typed word. A spoken "yes" never approves anything.
- **It shows what it really did.** Every step, command output, model and result on the screen comes from a real run.

## What you can say

| Area | Examples |
|---|---|
| Computer | "Open VS Code" · "Click the Save button" · "Volume 30" · "What is using my memory?" · "Lock the computer" |
| Screen | "Summarize what is on my screen" · "Read this window" |
| Files | "Find files containing budget 2026" · "Summarize the file plan.docx" · "Organize my Downloads folder" |
| Commands | "Check Git status in PowerShell" · "Run the tests" |
| Code | "Search my Java project for authentication bugs" · "Find out why the discount test fails and fix it" |
| Security | "Scan this project" · "Check this computer for signs of an attack" |
| Web | "Compare PostgreSQL and MongoDB for a small shop, with sources" |
| Everyday | "Remind me in 20 minutes" · "Kal subah 9 baje yaad dilana ki meeting hai" · "Aaj ka mausam" · "Kesariya bajao" |
| Memory | "Remember that I like short answers" · "What do you know about my project?" |
| Stop | "Stop" · "Stop everything" · the key `Ctrl+Alt+X` · the mouse in the top left corner |

Everyday commands like these work without any model. For the rest JARVIS needs one, see [models](docs/models.md).

## Install on Windows

You need Windows 10 or 11, 16 GB of memory for the local model, and about 10 GB of free disk space.

1. Download this repository (green button **Code**, then **Download ZIP**) and unpack it.
2. Open PowerShell in that folder and run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File install.ps1
   ```

   It asks before it installs Python, Node.js or Ollama. It needs no administrator rights for JARVIS itself.
3. Start **JARVIS** from the Start menu.

Updating, removing, other systems and help with problems: [docs/install.md](docs/install.md).

## The first five minutes

1. **Model.** Open **AI Models**. If the installer fetched `qwen3.5:4b`, press **Test**. You can also add a free cloud key, for example from Google AI Studio.
2. **Folders.** JARVIS may not open any folder at first. Allow some in **Settings > Files and commands**: "only read" or "read and change".
3. **Voice.** In **Settings > Voice** download the speech model once. Then hold `Ctrl+Alt+J` or the microphone button and speak. The wake word "Hey Jarvis" is a choice there, too.
4. **Try it.** "What is using my memory right now?" needs nothing else.
5. **What is missing?** `jarvis doctor` in a terminal lists what works on this computer and how to get the rest.

## Documents

| | |
|---|---|
| [Install, update, remove, repair](docs/install.md) | All options of the installer, backup and recovery, common problems |
| [Models](docs/models.md) | Ollama, changing models, free allowances, fallback, what leaves your computer |
| [Permissions and safety](docs/permissions.md) | The four levels, approvals, what is protected, and the limits of all this |
| [Voice](docs/voice.md) | Microphone, wake word, languages, voices and their licences |
| [Coding and security labs](docs/labs.md) | Supported stacks, how a change is made, scanners, active tests |
| [Architecture](docs/architecture.md) | How the parts fit together, for whoever works on the code |
| [Testing](docs/testing.md) | How to run the tests, what they cover, and what nobody has tried yet |
| [Third-party notices](THIRD_PARTY_NOTICES.md) | Packages, programs, models and services with their licences |

## What it does not do

- It controls the mouse, keyboard and windows on **Windows only**. On Linux and macOS everything else works.
- It never types passwords, never opens key files, never turns off your antivirus or firewall, and never attacks systems of other people.
- It has no push for Git and sends no messages by itself.
- A small local model makes mistakes. JARVIS checks every action with rules in code, not with the model's word, but answers in text can still be wrong.
- Commands you approve run with your own rights. There is no sandbox around them.

## Working on the code

```bash
python -m venv .venv
.venv/bin/pip install -e ".[voice,browser,security,dev]"     # Windows: .venv\Scripts\pip
cd ui && npm ci && npm run build && cd ..
.venv/bin/python -m jarvis start
.venv/bin/python -m pytest
```

Python 3.11 to 3.13 and Node.js 20.19, 22.12 or 24 are needed.

## Licence

No licence has been chosen for this code yet, so all rights stay with its owner. The parts it uses have licences of their own; two things matter most if you want to earn money with it: the ready-made wake word models and two of the three Hindi voices are for non-commercial use only. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
