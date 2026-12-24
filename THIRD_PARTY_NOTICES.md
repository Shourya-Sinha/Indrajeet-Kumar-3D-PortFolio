# Third-party notices

JARVIS uses the work of others. This page lists it with its licences, as named by the packages themselves in December 2026. The licence texts are inside the installed packages.

**No code of another project was copied into this repository.** The packages below are downloaded by `pip` and `npm` when you install JARVIS.

## Python packages

| Package | Licence | For |
|---|---|---|
| fastapi, pydantic | MIT | Server, checking of data |
| starlette, uvicorn, httpx, websockets | BSD-3-Clause | Server and connections |
| python-multipart | Apache-2.0 | Uploads |
| psutil, send2trash, pypdf | BSD-3-Clause | Processes, Recycle Bin, PDF |
| keyring | MIT | Credential store of the system |
| cryptography | Apache-2.0 or BSD-3-Clause | Encrypted file where no credential store exists |
| pillow | MIT-CMU | Pictures |
| numpy | BSD-3-Clause and others | Numbers |
| mss | MIT | Screenshots |
| comtypes, pycaw, winrt-* | MIT | Windows interfaces |
| tzdata | Apache-2.0 | Time zones on Windows |

With the extra `voice`:

| Package | Licence | Note |
|---|---|---|
| faster-whisper, ctranslate2, onnxruntime, sounddevice | MIT | |
| av | BSD-3-Clause | Its package contains FFmpeg (LGPL-3.0 or later) and the libraries x264 and x265 (GPL-2.0 or later) |
| espeakng-loader (Linux only) | names none | Contains eSpeak NG (GPL-3.0 or later) |

With other extras:

| Extra | Package | Licence |
|---|---|---|
| `piper` | piper-tts | **GPL-3.0 or later**. That is why it is not installed unless you choose it. |
| `browser` | playwright | Apache-2.0, contains Node.js (MIT) |
| `security` | semgrep | LGPL-2.1 or later, started as a program of its own |
| `security` | yara-python | Apache-2.0 |
| `camera` | opencv-python-headless | Apache-2.0, contains FFmpeg (LGPL-2.1) |

Only for development: pytest (MIT), pytest-asyncio (Apache-2.0), ruff (MIT), axe-core (MPL-2.0).

## Control panel

react, react-dom (MIT), lucide-react (ISC), the fonts IBM Plex Sans, IBM Plex Sans Devanagari and IBM Plex Mono (SIL Open Font License 1.1). Built with vite (MIT) and typescript (Apache-2.0).

## Models and voices

They are downloaded only when you ask for them.

| What | Licence |
|---|---|
| Wake word models of openWakeWord | **CC BY-NC-SA 4.0, not for commercial use.** The code of openWakeWord is Apache-2.0. |
| Whisper models, converted by Systran | MIT |
| Voice "Alba" | CC BY 4.0 |
| Voice "Northern English man" | CC BY-SA 4.0 |
| Voices "Pratham" and "Priyamvada" | **CC BY-NC-SA 4.0, not for commercial use** |
| Voice "Rohan" | IndicTTS licence of IIT Madras |
| Models in Ollama, such as Qwen | Each has its own, shown on its page at ollama.com |

## Programs JARVIS can use when you install them

| Program | Licence |
|---|---|
| Ollama | MIT |
| Git | GPL-2.0 |
| Gitleaks, Nuclei | MIT |
| OSV-Scanner, Trivy, ZAP | Apache-2.0 |
| Nmap | Nmap Public Source License. It restricts use inside commercial products. |
| Microsoft Edge, Google Chrome, Microsoft Defender | Terms of their makers |

## Services

| Service | Used for | Terms |
|---|---|---|
| Open-Meteo | Weather | Free without a key for private, non-commercial use, below 10,000 calls a day. Data: CC BY 4.0, named under each forecast. |
| Cloudflare | Speed test, your public address | Terms of Cloudflare |
| Wikipedia | Search without a key | Texts: CC BY-SA 4.0 |
| Tavily, Brave Search, SearXNG | Web search, if you set them up | Terms of the provider. Brave does not allow storing results, but JARVIS keeps them in its history; delete the conversation if that matters to you. |
| OSV | Known flaws in packages | Mostly CC BY 4.0 |
| YouTube, Spotify | Opened in your browser | Terms of the services |
| Cloud models | If you add a provider | Terms of the provider |

## Ideas

- [EricTechPro/jarvis](https://github.com/EricTechPro/jarvis) (AGPL-3.0, based on Roamies by Ken Kai) was read as a reference. Ideas were taken, no code: see [docs/architecture.md](docs/architecture.md).
- [Shourya-Sinha/Python_Jarvis](https://github.com/Shourya-Sinha/Python_Jarvis), the owner's earlier assistant, is the source of many everyday commands. Its code was not used.
