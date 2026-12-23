# Install, update, remove, repair

## What you need

| | |
|---|---|
| Windows | 10 or 11, 64 bit. Your normal account is enough. |
| Memory | 16 GB for the local model `qwen3.5:4b`. Without a local model 8 GB are enough. |
| Disk | About 1.5 GB for JARVIS with speech and scanners, 4 GB for the model, 0.5 GB for speech recognition. |
| Graphics card | Not needed. An NVIDIA card makes the local model and speech recognition faster. JARVIS finds it by itself. |
| Python and Node.js | The installer gets them if they are missing (Python 3.12, Node.js LTS). Python 3.14 does not work yet, because some packages have no version for it. |

## Install

Unpack the repository, open PowerShell in its folder and run:

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

The installer

1. finds Python and Node.js, or installs them with winget after asking,
2. builds the control panel,
3. puts JARVIS into `%LOCALAPPDATA%\Programs\JARVIS`,
4. adds the command `jarvis` and an entry in the Start menu,
5. offers to install Ollama and to download the first model (3.3 to 4 GB).

The execution policy is changed for this one run only.

| Option | Effect |
|---|---|
| `-Extras voice,browser,security` | What to add. This is also the default. `piper` adds natural voices (GPL-3.0), `camera` adds pictures from the camera. |
| `-Yes` | Takes the suggested answer to every question |
| `-SkipOllama` | Leaves Ollama out |
| `-NoShortcut` | No entry in the Start menu |

To add something later, run the installer again with the full list, for example `-Extras voice,browser,security,piper`. Do not install packages called `jarvis-...` from the internet: this project has none there.

## Start

From the Start menu, or in a terminal:

| Command | |
|---|---|
| `jarvis start` | Starts JARVIS and opens the control panel. `--no-browser` starts it silently, `--port 8766` uses another port. |
| `jarvis stop` | Stops it |
| `jarvis link` | Shows a code to pair another browser |
| `jarvis ask "what is using my memory"` | Asks from the terminal |
| `jarvis estop` | Emergency stop |
| `jarvis backup` | Saves a backup |
| `jarvis doctor` | Lists what works on this computer and what is missing |
| `jarvis autostart on` | Starts JARVIS when you sign in to Windows. `off` ends that. |

The control panel is at `http://localhost:8765`. Only this computer can open it, and only a browser you have paired with a code. A code works once, for ten minutes. A paired browser stays paired until it has not been used for 30 days.

## Update

Download the new version, unpack it and run `install.ps1` from there. It stops the running JARVIS, replaces the program and keeps your data.

## Remove

```powershell
powershell -ExecutionPolicy Bypass -File uninstall.ps1
```

Your data stays in `%LOCALAPPDATA%\Jarvis`. Add `-Data` to delete it too; you then have to type DELETE. API keys are in the Windows Credential Manager under `jarvis-desktop`, where you can remove them yourself. Python, Node.js and Ollama stay installed.

## Where things are

| | |
|---|---|
| `%LOCALAPPDATA%\Programs\JARVIS` | The program |
| `%LOCALAPPDATA%\Jarvis\settings.json` | All settings except keys |
| `%LOCALAPPDATA%\Jarvis\jarvis.db` | Memory, conversations, history, activity log |
| `%LOCALAPPDATA%\Jarvis\backups` | Backups, and copies of files that JARVIS changed |
| `%LOCALAPPDATA%\Jarvis\logs\jarvis.log` | Technical log. Keys are masked in it. |
| Windows Credential Manager | API keys |

Set the environment variable `JARVIS_HOME`, or use `jarvis --home <folder> start`, to keep the data elsewhere.

## Backup and recovery

**Memory > Backup and retention** makes, downloads and restores backups. A backup holds memory, conversations, settings and logs, but no keys.

- **Restoring** first backs up the present state, so it can be undone. Browsers you have signed out since then stay signed out.
- **Moving to another computer:** copy a backup file into the folder `backups` there, restore it, and enter your keys again.
- **Damaged settings:** JARVIS keeps the unreadable file as `settings.broken.json`, starts with the last good copy and tells you.
- **JARVIS changed a file and you want it back:** "Undo the last file change". The last 100 changes can be undone. If the file was changed again since, JARVIS leaves it alone.
- **It deleted a file:** look in the Recycle Bin. JARVIS refuses to delete where there is none, for example on a USB stick.

## When something does not work

`jarvis doctor` finds most causes. Otherwise:

| Problem | What to do |
|---|---|
| "JARVIS could not start on port 8765" | Another program uses the port: `jarvis start --port 8766` |
| The panel asks for a code | `jarvis link` |
| "No AI model is ready" | Open **AI Models**. Is Ollama running? Its icon is next to the clock. |
| The local model is very slow | It has to fit into the graphics card to be fast. Close other programs, or take a smaller one such as `qwen3.5:2b`. |
| "Not enough free memory" | JARVIS does not load a model when less than 1.5 GB would stay free. The limit is in **Settings > Speed and limits**. |
| Clicks do nothing in one program | It probably runs as administrator. Windows then blocks input from JARVIS. |
| It does not hear you | **Settings > Voice** names the problem. Is the speech model downloaded? Does Windows allow desktop programs to use the microphone (Settings > Privacy)? |
| A folder is refused | Allow it in **Settings > Files and commands** |
| Everything is refused | The emergency stop is on. Reset it at the top of the panel. |

For more detail: **Activity Logs**, or start with `jarvis start --verbose`. **Activity Logs > Diagnostics** writes a report without names, folders and keys that you can pass on.

## Linux and macOS

```bash
./install.sh                    # or: ./install.sh voice,browser,security,piper
```

JARVIS cannot control the desktop there. Everything else works on Linux. macOS has not been tried.
