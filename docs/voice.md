# Voice

You can talk to JARVIS in English, Hindi and Hinglish. Speech is recognized on your computer; nothing is sent anywhere unless you choose a cloud provider for it.

## Setting it up

1. **Settings > Voice > Understanding speech:** download a model once. `small` (484 MB) is the best balance for English and Hindi with 16 GB of memory.
2. **Wake word** (optional): download the wake word models (9 MB) if JARVIS should listen for "Hey Jarvis".
3. Hold `Ctrl+Alt+J` or the microphone button, speak, and let go. A short tap also works; JARVIS then notices by itself when you have finished.

If the microphone of the computer cannot be used, the panel offers the one of the browser.

## How JARVIS listens

| Choice | Microphone | When it reacts |
|---|---|---|
| While I hold a key (default) | Open only while you hold the key or button | To what you say meanwhile |
| After the wake word | Open all the time | Sound is checked for "Hey Jarvis" on this computer and thrown away. Only what follows is recognized. |
| Always | Open all the time | To everything that sounds like a request |
| Off | Closed | |

The state of the microphone is always visible at the top of the panel. Speech that is not meant for JARVIS is neither stored nor passed on to a model.

You can interrupt JARVIS while it speaks. "Stop" ends the task, "be quiet" only the voice.

**A spoken "yes" never approves an action.** Approvals are given in the panel.

## Languages

"Open VS Code", "VS Code kholo" and "वीएस कोड खोलो" do the same. Everyday commands (programs, volume, windows, reminders, weather, music, files) work without a model in all three.

In tests with artificial voices, English commands were understood in about half a second, and 24 to 29 of 32 Hindi sentences in one to two seconds. A real voice in a real room can do better or worse; nobody has measured that yet. If Hindi is understood badly, choose the model `medium`, or set the language to "Only Hindi". `medium` is slow without a graphics card.

## The voice of JARVIS

| Choice | |
|---|---|
| Windows voices | There at once. For Hindi, add the language in Windows under Time & language > Speech. |
| Piper | More natural. Install the extra `piper` ([how](install.md)) and download a voice (about 63 MB). |
| eSpeak | Simple and robotic, always there with the extra `voice` (GPL-3.0). Choose it under **Settings > Voice**. |
| Voice of the browser | If nothing else is there |

**Settings > Voice** sets when answers are spoken, how fast and how loud.

## Licences

This matters only if you want to use JARVIS commercially:

| Part | Licence |
|---|---|
| Wake word models ("Hey Jarvis", "Alexa", ...) | CC BY-NC-SA 4.0: **not for commercial use**. Alternative: "My own words", which uses speech recognition instead. |
| Hindi voices Pratham and Priyamvada | CC BY-NC-SA 4.0: **not for commercial use** |
| Hindi voice Rohan | Licence of IIT Madras. Read it before commercial use. |
| English voices | CC BY 4.0 (Alba), CC BY-SA 4.0 (Northern English man) |
| Program Piper | GPL-3.0 |
| Speech recognition (Whisper) | MIT |

## When it does not work

| Problem | What to do |
|---|---|
| The microphone stays off | **Settings > Voice** names the reason. Allow desktop programs to use the microphone in Windows (Settings > Privacy > Microphone). |
| The wake word is not heard, or too often | Move **Sensitivity** |
| JARVIS stops listening in the middle of a sentence | Raise **Pause that ends a sentence** |
| Understanding takes long | A smaller model, or a graphics card from NVIDIA |
| `Ctrl+Alt+J` does nothing | Another program uses it. Choose another key in **Settings > Desktop and browser**. |
