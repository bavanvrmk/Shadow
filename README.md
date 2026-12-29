# Shadow

[![Download Shadow for Windows](docs/download.svg)](https://github.com/bavanvrmk/Shadow/releases/latest/download/ShadowSetup.exe)

[Release notes](https://github.com/bavanvrmk/Shadow/releases/latest) · [CLI installation](#manual-setup-with-the-cli)

**A Windows assistant you can talk to, type to, and interrupt.**

Shadow can act as your shadow while you work. Ask it to read your timetable, open the apps you need, and put them side by side. Change your mind mid-task and tell it what to do instead.

Started for Hacktoberfest · **Under production** · Windows 10 and 11

[Quick start](#quick-start) · [First run](#first-run) · [Voice](#voice-and-speaker-verification) · [Privacy](#privacy-and-limits) · [Troubleshooting](#troubleshooting)

## What can it do?

| Try saying | What Shadow does |
| --- | --- |
| “Turn down my device volume.” | Adjusts the default Windows playback device and reads back the new level. |
| “Set brightness to thirty-five percent.” | Sets a supported built-in display to 35% and checks the result. |
| “Open File Explorer and click on Downloads.” | Opens or focuses Explorer and verifies the destination folder. |
| “Put WhatsApp and Spotify side by side.” | Finds both windows, arranges them and checks their positions. |
| “Write a short essay about solar power in Notepad.” | Generates a draft and types it into the target editor. |
| “Check my timetable for today’s classes.” | Reads the file linked to “my timetable” and uses the local weekday. |
| “What about tomorrow?” | Uses the previous question and checks the source again. |
| “Check WhatsApp for cancelled classes today.” | Reviews accessible recent chats for relevant updates from today and yesterday. |
| “Which chat is active?” | Checks the open WhatsApp conversation while the app is in front. |
| “What’s on my screen?” | Reads the active window using Windows OCR for a requested summary. |
| “What time is it?” | Answers simple time, date and arithmetic questions locally. |

**Try a complete voice session** after linking a timetable in [Settings](#link-a-file-to-a-keyword).

> **You** · Shadow, check my timetable for today.
>
> **You** · Open File Explorer.
>
> **You** · Click on Downloads.
>
> **You** · Stop listening.

Say the second line while the answer is visible. After a successful Explorer voice command, you have 15 seconds to name a supported folder without repeating “Shadow”. The last line turns off the microphone and plays a soft descending chime.

## Quick start

### Windows installer

Download [ShadowSetup.exe](https://github.com/bavanvrmk/Shadow/releases/latest/download/ShadowSetup.exe) while signed in to GitHub. It includes the native island and application source. You can install without Git, Rust or a terminal. Setup requires 64-bit Windows 10 or 11, an internet connection and WinGet if prerequisites are missing.

1. Close Shadow and double-click **ShadowSetup.exe**. Review the install location and desktop shortcut option.
2. Choose **Install Shadow**. Setup checks Python and Antigravity, uses WinGet for missing prerequisites, creates an isolated Python environment and installs the desktop dependencies. The first download can take several minutes.
3. If you haven't already signed in to Antigravity, choose **Sign in to Google** and finish the CLI's sign-in flow. Choose **Open Shadow** when ready. Voice enrollment takes place in the app.

Setup installs under `%LOCALAPPDATA%\Programs\Shadow` and adds a Start menu shortcut. Run setup again to repair the same installation. It preserves local preferences and the existing `.env` file. If setup fails, choose **Open log** to inspect `%LOCALAPPDATA%\ShadowSetup.log`. The installer is unsigned. Use a build you trust.

<details>
<summary>Build the installer from source</summary>

From the cloned repository on Windows with Rust, the MSVC linker and .NET Framework 4.8 installed, run the following in PowerShell.

```powershell
powershell.exe -NoProfile -File setup\build.ps1
```

The output is `dist\ShadowSetup.exe`. The package excludes local settings, logs, voice profiles and credentials. For an isolated install and repair check, use `powershell.exe -NoProfile -STA -File setup\test.ps1` with Python and Antigravity already installed.

</details>

### Manual setup with the CLI

Use **64-bit Windows**, Python 3.10 or later, Git, and a stable [Rust toolchain](https://rustup.rs/) with a Windows linker. For the MSVC toolchain, install Visual Studio Build Tools with **Desktop development with C++** and a Windows SDK. Install the Google Antigravity CLI (`agy`) for planning and AI answers.

#### 1. Clone main and install dependencies

Run these commands in PowerShell. The explicit Python path keeps the installation in the project’s virtual environment.

```powershell
git clone --branch main https://github.com/bavanvrmk/Shadow.git
cd Shadow
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

#### 2. Connect Antigravity

Sign in with the Windows account that will run Shadow. Skip the login command if you’re already signed in. The connection check makes a small live request.

```powershell
agy login
.\.venv\Scripts\python.exe -m core.verify_model
```

Shadow uses your Antigravity CLI session. No Gemini API key is required. If the executable is outside your PATH, set `ANTIGRAVITY_CLI` in `.env` to its absolute path. See [configuration](#configuration) for optional overrides.

#### 3. Build the island and start Shadow

```powershell
cargo build --locked --manifest-path native/Cargo.toml -j 1
.\.venv\Scripts\python.exe main.py
```

On subsequent launches, run just the last command from the project folder. Rebuild after changes to `native/`. To update an existing checkout with a clean working tree, run `git switch main` and `git pull --ff-only origin main`, then repeat the dependency and build steps.

## First run

The **cyan S** at the top of the screen opens Timeline. Click the waveform to listen or right-click it to type. Click a running task’s status to inspect **Plan**, **Tools**, and **Reply**. During speech the island expands with captions and highlights details such as times and numbers. Click the reply to read the full answer.

| Control | Action |
| --- | --- |
| **Ctrl+Space** | Open the command input |
| **Ctrl+Shift+Space** | Toggle listening |
| **Ctrl+T** / **Ctrl+,** | Open Timeline / Settings while Shadow has focus |
| **Esc** | Collapse the focused island |
| **Stop square** | Stop the task or spoken reply |
| **Ctrl+K** | Open command search in the web workspace |

Shadow also starts a local workspace, normally at [127.0.0.1:8000](http://127.0.0.1:8000/). If that port is busy, use the address printed at startup. **More settings** opens the web workspace. Run `main.py --settings` to open native Settings directly. The classic palette is available with `--classic` and serves as the fallback when the Rust binary is missing.

### Link a file to a keyword

1. In web **Settings**, select **Add keyword**.
2. Enter a phrase such as `my timetable` and the full path to a local file. Save preferences.
3. Ask “Shadow, check my timetable and summarize today’s classes.”

Shadow rereads the file for each request. Links live in `%LOCALAPPDATA%\Shadow\keywords.json`. Supported formats include text-based PDF, TXT, Markdown, CSV, DOCX and XLSX. Files are limited to 20 MB. Extraction covers up to 24,000 characters, 30 PDF pages or five sheets with 500 rows and 40 columns per sheet. Scanned PDFs need separate OCR. Check complex tables against the original.

## Voice and speaker verification

The microphone starts **off**. Allow desktop microphone access in Windows, then open **Settings → Voice** to choose the microphone, input mode, spoken answers and preferred name. Shadow defaults to **Boss**. The cyan dot shows that listening is still active when the island contracts.

| Mode | Who can issue voice commands? |
| --- | --- |
| **Only my voice** (default) | Read the three setup phrases in a quiet room. Commands stay disabled until enrollment finishes. |
| **Any voice** | Anyone within microphone range can issue commands and answer open prompts. |
| **Off** | Microphone activation and recalibration are disabled. Typing and spoken answers remain available. |

Use **Recalibrate voice** after changing microphones or if matches become unreliable. Cancelling keeps the previous profile. Shadow stores three encrypted voice embeddings under the current Windows account using DPAPI. It checks speech before transcription of commands, including interruptions and replies. Longer utterances are checked in separate sections for speaker changes. **Speaker matching cannot reliably prevent recordings or impersonation.**

### Talk, interrupt and steer

- **Start** with “Shadow” or “Hey Shadow”. Try “Shadow, am I audible?” to check recognition. This confirms that Shadow heard you.
- **Follow up** while an answer is visible. Ask “What about tomorrow?” or “Repeat that slower.” Shadow can use up to three recent question-and-answer pairs.
- **Change direction** with “Shadow, open Paint instead.” New instructions steer the active task. They do not create a separate queue.
- **Pause, resume or cancel** with “Shadow, pause”, “Shadow, resume” or “Shadow, stop”. Say “never mind” or click **×** to dismiss a question.
- **Mute** with “stop listening” or “mute microphone”, even without the wake word. Use the microphone shortcut to resume.

<details>
<summary>Local voice models, downloads and licenses</summary>

Shadow prefers [Cohere Transcribe 2 Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano) (Apache-2.0) through [transcribe.cpp 0.6](https://github.com/handy-computer/transcribe.cpp/releases/tag/v0.6.0) (MIT). Place the Windows x64 runtime DLLs and [cohere-transcribe-2.0-nano-Q4_K_M.gguf](https://huggingface.co/handy-computer/cohere-transcribe-2.0-nano-gguf) in `%LOCALAPPDATA%\Shadow\transcribe`, or set `SHADOW_TRANSCRIBE_DIR` to their absolute folder in .env. Use trusted native libraries only. Without an override, Shadow also detects an existing `%LOCALAPPDATA%\BUADive-Computer\voice-0.6` installation. The files are not bundled. Warmup runs on synthetic silence without activating the mic. Voice commands and wake words are designed for English.

Allow desktop microphone access. If the Nano runtime or model is missing, Shadow falls back to Parakeet. On first use the fallback downloads about 483 MB into `%LOCALAPPDATA%\Shadow\speech`. Allow about 1.2 GB of free space for installation. Shadow verifies the archive and model files, then removes the archive. If interrupted, turn voice mode back on to resume. Later speech recognition runs offline. The model stays in memory for faster microphone restarts until you exit Shadow. Each new session starts with empty audio buffers. The bar distinguishes “Speech detected…”, “Checking voice…” and “Transcribing…”. If a command is missed while idle, the bar briefly indicates whether the voice match, wake word, audio level or transcription was the issue. A stalled microphone stream reconnects automatically up to twice per session. Shadow discards partial speech on reconnection.

Shadow uses [sounddevice](https://github.com/spatialaudio/python-sounddevice) (MIT) for capture and [Silero VAD](https://github.com/snakers4/silero-vad) (MIT) to detect speech. [NVIDIA Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)) provides fallback English transcription. Shadow uses the [quantized INT8 ONNX export](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8) from [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0) on CPU. The model weights are unchanged from that export.

Speaker verification downloads an additional 30 MB on first use. It uses [3D-Speaker CAM++](https://github.com/modelscope/3D-Speaker) (Apache 2.0 project), the English VoxCeleb [sherpa-onnx export](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) and cosine similarity. Shadow keeps microphone audio in memory and saves three voice embeddings locally, encrypted for the current Windows account with DPAPI. Shadow checks their average first. A borderline command can also pass if two individual samples support the match. Older single-average profiles still work. Recalibrate once to use the new comparison.

The default voice is [Supertone Supertonic 3](https://huggingface.co/Supertone/supertonic-3) (OpenRAIL model license), replacing Kokoro. Shadow uses the [sherpa-onnx INT8 export](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models) with English speech, preset 7 and five inference steps. On first launch with this voice selected, Shadow verifies a 129 MB download and loads it in the background. Windows SAPI via [comtypes](https://github.com/enthought/comtypes) (MIT) provides a lightweight alternative and speaks during installation. Both run locally. Existing Windows and text-only choices are preserved.

</details>

## Desktop and workspace tools

**Device controls.** Relative volume and brightness commands default to 10 percentage points. Say “increase brightness by five percent” for a smaller change or “set volume to 30%” for a specific level. Windows Core Audio controls the default output. Brightness requires one active WMI-compatible display. External monitors without WMI support are excluded.

**Apps and folders.** Common apps can launch or regain focus directly. Explorer recognizes Desktop, Documents, Downloads, Music, Pictures and Videos, including redirected folders. Shadow checks the window and resulting path. More complex requests use Antigravity to plan actions and recover from missing controls.

**WhatsApp Desktop.** Sign in to the English Windows app and keep Chats accessible. Try “Find Alex on WhatsApp” or “Draft a message to Alex saying I’ll be late.” If several names match, speak the name or choice number. Recent-message checks can miss updates outside the chats Shadow reviews.

> [!WARNING]
> Explicit send commands can deliver a real message. Use **draft** or **preview** to prepare text without sending. Voice sends include a three-second correction window. Stopping a task cannot recall an action already submitted.

**Research and documents.** Open **Agent tasks** at `/agent` to provide source material, review evidence and export documents. Enable internet research per task and configure `BRAVE_SEARCH_API_KEY` for search. Optional SMTP and WhatsApp Business delivery use separate credentials. Review the destination and content before delivery. See the [workspace guide](docs/adaptive-agent.md) for configuration, verification and recovery.

## How it works

| Component | Responsibility |
| --- | --- |
| [Rust island](native/src) | Uses eframe/egui to render the Windows island, captions, Timeline and Settings. Exchanges state with Python over private process pipes. |
| [Python controller](ui/native.py) | Routes keyboard and voice input, manages replies and keeps the desktop UI responsive. |
| [Task engine](core/agent) | Uses dedicated tools for supported local requests. For other desktop tasks, Antigravity proposes actions and the engine checks their results. |
| [Live window verification](core/agent/video.py) | Tracks the selected window with Windows Graphics Capture. OpenCV checks motion and stability locally. Windows controls, paths and requested OCR provide additional evidence. |
| [Local workspace](src/architecture) | Serves history, settings, research and exports through FastAPI. |

The desktop and web interfaces share a dark cyan palette. Saved commands can be submitted as fresh requests. Shadow checks the current context instead of blindly replaying recorded steps. When an outcome is uncertain, it can pause to avoid duplicating an action.

### Configuration

Keep credentials in the ignored `.env` file. Restart Shadow after editing it. See [`.env.example`](.env.example) for the full list.

| Setting | Purpose |
| --- | --- |
| `ANTIGRAVITY_CLI` | Absolute path to the signed-in CLI if automatic discovery fails |
| `ANTIGRAVITY_MODEL` | Pin a model listed by `agy models`. Leaving it blank uses Helium Low with Hydrogen Low as a backup. |
| `SHADOW_PRELOAD_PLANNER` | Set to `0` to disable advance planning prompts and avoid their quota use |
| `SHADOW_TRANSCRIBE_DIR` | Absolute folder containing the Nano runtime and model |
| `ROI_DASHBOARD_PORT` | Preferred local workspace port, default `8000` |
| `AGENT_MAX_STEPS`, `AGENT_MAX_REPLANS`, `AGENT_TASK_TIMEOUT` | Bound task execution and retries |

**Live window verification** can be disabled for new tasks in Settings. Raw window video stays in local memory. The CLI receives structured observations. Set `SHADOW_STRICT_VISION=1` for additional model review of supported focus and hover checks.

## Privacy and limits

- Speech recognition and voice matching run locally. Google can receive recognized commands, prior conversation, document or message excerpts, selected control labels, window metrics and requested OCR text. The research toggle controls separate retrieval tools. Redaction can miss sensitive information.
- Task history can contain sensitive text. Use only material you’re authorized to process. Keep credentials, voice profiles, local settings and logs out of Git.
- Enter passwords directly in the destination app. Critical approvals require a deliberate click. Keep the target window visible and review important results.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| The classic bar appears | Build the Rust shell and check for `native\target\debug\shadow.exe`. Restart Shadow. |
| The microphone does not respond | Check Windows microphone access, the selected input and the level meter. Verify that voice input is enabled. |
| Short commands are rejected | Speak a complete phrase such as “Shadow, stop reading”. Recalibrate at your usual distance. |
| Planning fails | Run `agy login` and the connection check above under the same Windows account. |
| Screen text is missing | Install the Windows OCR language pack for the text and keep the relevant window visible. |

## Verification

Run from the repository root after building the island. The island check opens the real Windows UI and mocks task dispatch.

```powershell
.\.venv\Scripts\python.exe -m pip install pytest httpx
.\.venv\Scripts\python.exe -m pytest tests -q
cargo test --locked --manifest-path native/Cargo.toml
.\.venv\Scripts\python.exe scripts/check_native_ui.py
.\.venv\Scripts\python.exe scripts/check_island.py
```

## Dependencies and attribution

| Library | Role | License |
|---|---|---|
| [eframe / egui](https://github.com/emilk/egui) | Native Windows interface | MIT or Apache-2.0 |
| [pycaw](https://github.com/AndreMiras/pycaw) | Windows audio endpoint controls | MIT |
| [windows-capture](https://github.com/NiiightmareXD/windows-capture) | Live window monitoring | MIT |
| [PyWinRT](https://github.com/pywinrt/pywinrt) | Windows OCR bindings | MIT |
| `CustomTkinter` | Prompts and fallback palette | MIT |
| `PyQt5` | Toast notification HUD | GPL / Commercial |
| `mss` | Fast DPI-aware screen capture | MIT |
| `PyAutoGUI` | Mouse and keyboard automation | BSD |
| `OpenCV` | Image processing for PII blurring | Apache 2.0 |
| `FastAPI` | ROI web dashboard backend | MIT |
| `NumPy` | MSE visual state comparison | BSD |
| `keyboard` | Global hotkey fallback | MIT |
| `python-docx` | DOCX export and extraction | MIT |
| `openpyxl` | XLSX export and extraction | MIT |
| `reportlab` | PDF generation | BSD |
| `pypdf` | PDF text extraction and reopen validation | BSD |
| `python-dotenv` | Optional local `.env` configuration | BSD |
| [uiautomation](https://github.com/yinkaisheng/Python-UIAutomation-for-Windows) | Windows control discovery, input verification and WhatsApp chat lookup | Apache-2.0 |
| Brave Search API / Meta WhatsApp Business Cloud API | Optional research / messaging services | Provider terms |

AI coding assistance contributed to the task runtime, tests, and interface integration.

## License

Shadow is available under the [MIT License](LICENSE). Third-party libraries, models, and services retain their own licenses and terms.
