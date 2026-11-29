# Jarvis (desktop)

A voice assistant for your terminal on Windows and macOS. Push to talk, and Jarvis listens with
Groq Whisper, thinks with a Groq-hosted model, and answers out loud with an ElevenLabs voice,
starting to speak while the rest of the reply is still being written.

```
○ Ready  Press Enter to talk (or type a message and press Enter)
● Listening  Listening… press Enter when you're done
◐ Thinking  transcribing…
You: what should I cook tonight
▶ Speaking
Jarvis: Something quick, I'd say. Pasta with whatever's lurking in the fridge never lets anyone down.
```

## What you need

- **Python 3.12 or newer** ([python.org/downloads](https://www.python.org/downloads/)). On Windows, tick **"Add python.exe to PATH"** in the installer.
- A **Groq API key** (free): [console.groq.com/keys](https://console.groq.com/keys) → *Create API Key*.
- An **ElevenLabs API key**: [elevenlabs.io/app/settings/api-keys](https://elevenlabs.io/app/settings/api-keys) → *Create API Key*. Give it access to *Text to Speech* (and *Models* read, used for a startup check).
- A microphone and speakers or headphones. Headphones stop Jarvis hearing himself.

## Setup

### macOS

```bash
cd jarvis-desktop
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
open -e .env            # paste your two keys, save
python main.py
```

The first time Jarvis listens, macOS asks whether **Terminal** (or iTerm, or VS Code) may use the microphone. Click **Allow**. If you clicked *Don't Allow*, go to **System Settings → Privacy & Security → Microphone** and turn your terminal app on, then restart the terminal.

### Windows: the easy way

Double-click **`Start Jarvis.bat`** in this folder. The first time, it installs Python if needed, sets everything up, and opens Notepad so you can paste your two keys. After that, double-clicking it just starts Jarvis. If Windows shows "Windows protected your PC", click **More info → Run anyway**.

### Windows (PowerShell)

```powershell
cd jarvis-desktop
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
notepad .env            # paste your two keys, save
python main.py
```

If PowerShell says running scripts is disabled, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or use `.venv\Scripts\activate.bat` from Command Prompt instead.

If Jarvis hears nothing, open **Settings → Privacy & security → Microphone** and make sure *Microphone access* and *Let desktop apps access your microphone* are both on.

### Every time after that

```
cd jarvis-desktop
source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
python main.py
```

## Using it

- Press **Enter**, talk, and press **Enter** again when you're done. Or type a message and press Enter.
- Say **"goodbye"** or **"shut down"** to exit, or press **Ctrl+C**.
- Prefer holding a key? Put `PTT_MODE=hold` in `.env`. It defaults to the space bar; choose another key with `PTT_KEY=f9`, `right_ctrl`, `right_alt` and so on. Quick taps are ignored, so typing a space elsewhere won't wake him. On macOS, hold mode also needs your terminal allowed under **Privacy & Security → Accessibility** and **Input Monitoring**.
- Edit **`personality.txt`** to change how Jarvis talks. Changes apply to your next question, with no restart needed.

Options:

| Command | What it does |
|---|---|
| `python main.py` | Normal voice mode |
| `python main.py --text` | Type instead of talk (no microphone needed) |
| `python main.py --mute` | Print replies instead of speaking (no ElevenLabs key needed) |
| `python main.py -v` | Also show how long each stage took (speech-to-text, first word, first audio) |

## Models

Groq retires models regularly, and its **Llama models became Enterprise-only in August 2026**. So
Jarvis asks Groq which models *your* key can use at startup and picks:

- **Speech-to-text:** `whisper-large-v3-turbo` (the fastest), otherwise `whisper-large-v3`.
- **Brain:** a Llama model if your plan has one (`llama-3.3-70b-versatile`, then `llama-3.1-8b-instant`), otherwise Groq's fast replacement `openai/gpt-oss-20b`. Jarvis tells you at startup which one it chose.

To force a model, set `STT_MODEL=` or `LLM_MODEL=` in `.env` (see [console.groq.com/docs/models](https://console.groq.com/docs/models)).

The voice is ElevenLabs voice `wDsJlOXPqcvIUKdLXjDs` with the low-latency `eleven_flash_v2_5` model. Change them with `ELEVENLABS_VOICE_ID=` / `TTS_MODEL=`.

## Checking each piece

Run these from the `jarvis-desktop` folder (with the virtual environment active):

| Script | Checks |
|---|---|
| `python scripts/test_mic.py` | Microphone level meter. `--list` shows device numbers for `MIC_DEVICE` / `SPEAKER_DEVICE` in `.env` |
| `python scripts/test_tts.py` | Speaks a test line through ElevenLabs. `--save hello.wav` writes a file instead |
| `python scripts/test_stt.py` | Records 5 seconds and transcribes it, or `python scripts/test_stt.py hello.wav` transcribes a file |
| `python scripts/test_llm.py "question"` | Asks the brain one question and streams the answer |

A full round trip with no microphone: `python scripts/test_tts.py --save hello.wav` then `python scripts/test_stt.py hello.wav`.

Automated tests (no keys, network or audio needed, because they use stand-in services):

```
pip install -r requirements-dev.txt
python -m pytest tests -q
```

## Troubleshooting

- **"The audio library couldn't load … PortAudio"**: on Windows and macOS, `sounddevice` normally brings PortAudio with it. If you still see this, reinstall it with `pip install --force-reinstall sounddevice==0.5.6`. On macOS with Homebrew Python you can also run `brew install portaudio`. On Linux: `sudo apt install libportaudio2`.
- **"I didn't hear anything"**: run `python scripts/test_mic.py`. If the meter doesn't move, check the privacy settings above, or pick the right mic: `python scripts/test_mic.py --list`, then put `MIC_DEVICE=<number>` in `.env`.
- **No sound, or the wrong speakers**: set `SPEAKER_DEVICE=<number>` from the same list. On Windows, Bluetooth headsets sometimes switch into a low-quality "hands-free" mode when the mic opens. Choose the headset's *Stereo* output, or use a separate mic.
- **Jarvis answers with the computer's own voice and says something about ElevenLabs**: your ElevenLabs key, voice ID or credit is the problem. The red error line says which. `python scripts/test_tts.py` shows the full message.
- **"My Groq key isn't working"**: check `GROQ_API_KEY` in `.env`. Free Groq keys have per-minute limits; if Jarvis says he's rate limited, wait a few seconds.
- **Garbled characters on Windows**: use Windows Terminal (the default on Windows 11) rather than the old console.

## How it's built

| File | Job |
|---|---|
| `main.py` | The loop: listen → transcribe → think → speak, status lines, friendly error handling, exit phrases |
| `config.py` | Reads `.env` |
| `audio_in.py` | Microphone, a simple voice detector, and push-to-talk "triggers" |
| `stt.py` | Groq Whisper |
| `llm.py` | Groq chat, streaming, last 10 turns of memory |
| `models.py` | Picks models your Groq key can use |
| `tts.py` | ElevenLabs streaming, splitting the reply into sentences, playback, backup system voice |
| `personality.py` / `personality.txt` | Jarvis's personality |
| `ui.py` | Terminal output |

**Why it's quick:** the reply streams from Groq. As soon as the first sentence is complete, it goes to ElevenLabs, and the audio plays chunk by chunk as it arrives (raw PCM, so no decoding). The next sentence is fetched while the current one plays. The microphone stays open between turns, so the first word isn't clipped, and the connections to both services are kept open.

### Ready for later

- **Wake word ("Hey Jarvis")**: add a `WakeWordTrigger` in `audio_in.py` that waits for the phrase, then uses `Recorder.record_until_silence()`. That method already exists and stops recording when you stop talking.
- **Tools** (open apps, time, web search, music): `Brain(tools=...)` already runs the tool-calling loop. Pass any object with `schemas()` and `call(name, args)`.
- **Interrupting Jarvis**: `Speaker.stop()` cuts the audio instantly, and `reply(text, cancel=event)` stops the reply from streaming. All that's missing is listening for a key while he talks.

Keys live only in `.env`, which is git-ignored. Never commit it.
