# Shadow

**A Windows assistant you can talk to, type to, and interrupt.**

Shadow can act as your shadow while you work. Ask it to arrange your windows, check a schedule, or draft something in another app. If your plans change, tell it what to do instead.

We started Shadow for Hacktoberfest. **Shadow is under production** and still in active development.

## What can it do?

Imagine getting ready for class. Start with “Shadow, what classes do I have today?” If you’ve linked your timetable in Settings, Shadow can read it and speak the answer. Then ask “Did anyone cancel class?” to check recent WhatsApp chats. It may miss updates outside the conversations it reviews.

| Try saying | What Shadow can do |
| --- | --- |
| “Open WhatsApp and Spotify side by side.” | Launch both apps and check their window positions. |
| “Write a short essay about solar power in Notepad.” | Generate the text and type it into the editor. |
| “What about tomorrow?” | Use the previous question and its source to answer a follow-up. |
| “Repeat that slower.” | Replay a spoken answer at a lower speed. |
| “Never mind.” | Cancel a question Shadow is waiting for you to answer. |

The desktop and browser workspace use the dark cyan Shadow design. Legacy theme keys resolve to the same palette.

**Windows device controls** use pycaw (MIT) for default playback volume and Windows WMI for the built-in display. Try “turn down my device volume”, “increase brightness by 5 percent”, or “set volume to 35%”. Relative adjustments default to 10 percentage points. Shadow checks the resulting level with Windows. External monitors without WMI brightness support are excluded.

Press **Ctrl+Space** to type or **Ctrl+Shift+Space** to listen. Say “Shadow” to start a voice command. While an answer is visible, you can ask a follow-up without repeating the name.

## How Shadow works

Google Antigravity plans the steps. Shadow runs them on Windows using window controls, keyboard input, and mouse actions. It checks the result before moving on and can ask the planner for another approach if an action fails. If it needs more information, you can answer by voice or click **×** to cancel.

The desktop app also starts a local workspace for task history, research, and document exports. Shadow can check citations against retrieved text, but you should review the conclusions yourself.

## Setup and Usage

### Prerequisites

- Windows 10/11
- Python 3.10+
- Internet access and a signed-in Google Antigravity CLI for model features


### 1. Clone the Repository

```bash
git clone --branch phase/shadow https://github.com/bavanvrmk/Shadow.git
cd Shadow
```

### 2. Install Python Dependencies

```bash
pip install pillow customtkinter pyqt5 mss pyautogui opencv-python numpy fastapi uvicorn keyboard jinja2
pip install -r requirements-agent.txt
```

### 3. Configure Google Antigravity

In PowerShell, create the ignored environment file if needed.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Install Google Antigravity CLI (tested with 1.6.1) and sign in with `agy login` under the Windows user running Shadow. An existing CLI sign-in works. No Gemini API key is required. If `agy` is missing from PATH, Shadow also checks `%USERPROFILE%\.gemini\bin\agy.exe`. Optionally set `ANTIGRAVITY_CLI` to the executable’s absolute path and `ANTIGRAVITY_MODEL` to a model listed by `agy models`. Restart after changing these values.

Run `python -m core.verify_model` or use **Settings → Test connection**. The default planner uses Antigravity Helium Low. At startup and when replacing a used planner, Shadow can send the static planning instructions ahead of time. This consumes additional CLI quota. Set `SHADOW_PRELOAD_PLANNER=0` to disable preloading. Each conversation accepts only one actual planning request. A cold worker is available during setup. Hydrogen Low can also receive the request if validation fails or planning exceeds 650 ms for cold workers or 3.5 seconds for prepared workers. The first valid response wins. Setting `ANTIGRAVITY_MODEL` pins one model and disables the backup. CLI sessions use your signed-in account and may retain conversation history.

**Privacy** — Google can receive commands, document excerpts, recognized speech, selected control labels, video metrics and requested OCR text. The research toggle controls separate retrieval tools. Only use data approved for cloud processing. Redaction may miss sensitive information.

### 4. Build the Windows island and run Shadow

Install a stable Rust toolchain with a working Windows linker. Build once from the project root and rebuild after native changes.

```powershell
cargo build --locked --manifest-path native/Cargo.toml -j 1
python main.py
```

Shadow docks at the top of your screen. Click the cyan **S** to open Timeline. Click the waveform to start listening, then say “Shadow” and your command. Click the status to reveal **Plan**, **Tools**, and **Reply**. Click the reply to read the full spoken answer. The square stops a task or playback. The microphone button turns listening off. The small cyan dot means the mic remains active even when the notch contracts.

Right-click the waveform or press **Ctrl+Space** to type. In the focused window, **Ctrl+T** opens Timeline, **Ctrl+,** opens Settings and **Esc** collapses the window. Choose a microphone in Voice and save before listening. The meter uses the active stream. The Model tab shows speech engine readiness. More settings opens the local web workspace.

The [Rust eframe/egui](https://github.com/emilk/egui) shell (MIT or Apache-2.0) draws the island and workspace. It communicates with the Python controller over private process pipes. Python still handles planning, desktop automation, speech, confirmations and answer overlays. Use `python main.py --settings` to open settings or `python main.py --classic` for the earlier palette, also used when the Rust binary is absent. If the configured dashboard port is occupied, use the available loopback URL printed at startup.

#### Local speech engine

Shadow prefers [Cohere Transcribe 2 Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano) (Apache-2.0) through [transcribe.cpp 0.6](https://github.com/handy-computer/transcribe.cpp/releases/tag/v0.6.0) (MIT). Place the Windows x64 runtime DLLs and [cohere-transcribe-2.0-nano-Q4_K_M.gguf](https://huggingface.co/handy-computer/cohere-transcribe-2.0-nano-gguf) in `%LOCALAPPDATA%\Shadow\transcribe`, or set `SHADOW_TRANSCRIBE_DIR` to their absolute folder in .env. Use trusted native libraries only. Without an override, Shadow also detects an existing `%LOCALAPPDATA%\BUADive-Computer\voice-0.6` installation. The files are not bundled. Warmup runs on synthetic silence without activating the mic. Voice commands and wake words are designed for English.

#### Other launch options

```bash
# Full application
python main.py

# Integration test (Phases 1+2)
python run_integration_test.py

# ROI Dashboard only
uvicorn src.architecture.roi_dashboard:app --host 127.0.0.1 --port 8000
```

### 5. Usage

#### Voice commands on Windows

In **Settings → Voice**, enter a preferred name under **What should I call you?** and save. Shadow uses **Boss** by default. Clear the field to skip the greeting. The name is added when presenting replies and does not change message drafts or saved evidence.

During spoken replies the notch expands to show captions. Gold marks numbers, times, days and important updates such as cancellations. The cyan underline estimates the current word from audio progress within each phrase. Click the caption to read the full answer.

Standalone local time, date and simple arithmetic questions use the computer clock and exact rational arithmetic. Questions involving other locations or additional actions still use the planner. For linked PDF, DOCX and XLSX files, Shadow checks the current file contents before reusing extracted text. Up to four extractions are kept in memory. Answers are generated from the evidence on each request.

Open Shadow with **Ctrl+Space** and click the microphone, or press **Ctrl+Shift+Space**. The microphone starts off. Once enabled, it stays on while tasks run and after completion. Hiding the command bar leaves a small listening indicator. Click it to reopen the bar. Say “stop listening” or “mute microphone” even without the wake word to turn the microphone off with a short, descending two-note chime. Use the shortcut to resume. Shadow suspends listening during manual sign-in prompts and resumes when they close.

Try “Shadow, open File Explorer and click on Downloads”. For 15 seconds after a successful Explorer voice command, you can say “go to Documents” without repeating Shadow. Shadow refocuses the same Explorer window if needed. Downloads, Desktop, Documents, Pictures, Music and Videos use Windows folder locations. Shadow checks the active window and resulting folder before reporting success.

Choose **Voice recognition** in [Settings → Voice](http://127.0.0.1:8000/settings#voice) and click **Save Preferences**. Changes apply to the current listening session and persist across restarts. Switching modes preserves your saved profile.

- **Only my voice** is the default. On first use, read the three displayed phrases in a quiet room. Commands stay disabled until setup finishes. Shadow checks each new utterance against the saved voice profile before accepting a wake word, command, correction, interruption or conversational reply. Only the verified segment goes to transcription. Longer commands are also checked in consecutive sections for speaker changes. This is a voice filter and cannot reliably prevent replay or impersonation.
- **Any voice** skips speaker verification and setup. Anyone near the microphone can give commands and reply to open questions while listening is on. New commands still need the wake word.
- **Off** stops listening and disables microphone activation and recalibration. Typed commands and spoken answers remain available. After re-enabling voice input, press **Ctrl+Shift+Space** to start listening.

- Start a new task with **“Shadow”** or **“Hey Shadow”**. If you pause after the name, begin the request within about 3.5 seconds. When Shadow asks a question, answer directly while the voice prompt is visible.
- While a spoken answer is visible, interrupt it or ask a follow-up without repeating the name. For example, ask “What about tomorrow?” after a timetable answer. Shadow uses up to three recent question and answer pairs and checks the same source again. While the panel is visible, you can also open, focus or arrange named apps. Try “Open WhatsApp” or “Place Edge and Notepad side by side”. Shadow verifies WhatsApp focus through the Windows foreground handle and process without capturing private chats. Use the wake word for other desktop commands. Dismissing the panel ends the conversation. The panel remains available for at least 16 seconds after speech finishes. Task history retains these exchanges.
- Shadow keeps speaking while it identifies a possible interruption. During playback, use a clear question like “What about tomorrow?” or a control like “pause”. It waits for a verified speaker and transcript before interrupting, checks unaddressed replies against recent room noise, and compares microphone input with recent Supertonic playback to reduce echoes. Very short or quiet replies can be missed. Try “Shadow, stop reading” if “stop” is too short.
- “Shadow, open Paint instead” replaces unfinished steps. “Shadow, while you’re at it, check the result” updates the same plan. Shadow waits for the current input to settle and uses the latest revision. It does not queue follow-ups or replay saved workflows.
- Say “Shadow, pause” and “Shadow, resume” to hold and continue. “Shadow, stop” cancels the active task. An input already in progress may finish.
- When a voice question is open, click **×**, press **Esc** with the prompt or island focused, or say “cancel” or “never mind”. This cancels the waiting task and discards any pending voice reply. A critical action still requires an explicit click to proceed.
- If WhatsApp cannot find a unique chat, a translucent subtitle shows similar names. Say “number one” or “the second one”, or give the corrected name, spelling it letter by letter if needed. Tap the subtitle to turn listening on if needed. Shadow keeps the original message and verifies the selected chat before sending. A fuzzy suggestion alone cannot authorize a send.
- Explicit voice sends include a three-second preview. Say “Shadow, stop” or “Shadow, instead of saying hi, say how are you” during the preview. Shadow waits for detected speech to finish. It cannot undo a submitted message.

Allow desktop microphone access. If the Nano runtime or model is missing, Shadow falls back to Parakeet. On first use the fallback downloads about 483 MB into `%LOCALAPPDATA%\Shadow\speech`. Allow about 1.2 GB of free space for installation. Shadow verifies the archive and model files, then removes the archive. If interrupted, turn voice mode back on to resume. Later speech recognition runs offline. The model stays in memory for faster microphone restarts until you exit Shadow. Each new session starts with empty audio buffers. The bar distinguishes “Speech detected…”, “Checking voice…” and “Transcribing…”. If a command is missed while idle, the bar briefly indicates whether the voice match, wake word, audio level or transcription was the issue. A stalled microphone stream reconnects automatically up to twice per session. Shadow discards partial speech on reconnection.

Shadow uses [sounddevice](https://github.com/spatialaudio/python-sounddevice) (MIT) for capture and [Silero VAD](https://github.com/snakers4/silero-vad) (MIT) to detect speech. [NVIDIA Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)) provides fallback English transcription. Shadow uses the [quantized INT8 ONNX export](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8) from [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0) on CPU. The model weights are unchanged from that export.

Speaker verification downloads an additional 30 MB on first use. It uses [3D-Speaker CAM++](https://github.com/modelscope/3D-Speaker) (Apache 2.0 project), the English VoxCeleb [sherpa-onnx export](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) and cosine similarity. Shadow keeps microphone audio in memory and saves three voice embeddings locally, encrypted for the current Windows account with DPAPI. Shadow checks their average first. A borderline command can also pass if two individual samples support the match. Older single-average profiles still work. Recalibrate once to use the new comparison.

**Recalibrate voice** in [Settings](http://127.0.0.1:8000/settings) under **Voice** starts a new three-phrase setup immediately. Use it after switching microphones or if recognition becomes unreliable. Only the intended speaker should read the phrases. Shadow replaces your local profile after all three pass and restores the previous listening state. Tap the prompt or press **Ctrl+Shift+Space** to cancel and turn off the mic. Cancelling or a failed setup leaves the saved profile intact. Recalibration also works if the old profile is unreadable.

Shadow boosts low-level audio for speech detection only. Quiet speech must stand out from the room noise. For rapid replies, Shadow measures the quiet gap after the previous phrase when possible. Speaker verification checks the original clip first. A close match on a short word can get up to two retries with synthetic silence at both ends. This adds no listening delay or audio from nearby speakers. A weaker short word requires a three-sample profile, a stronger second reading, and a final match against both the average and at least two samples. If transcription produces a possible sound-alike for “Shadow”, a second decoding must recover the exact wake word and agree on the remaining words before it can start a new command.

For speech lasting at least 1.8 seconds, Shadow also checks separate sections at the beginning and end. Both must match your profile with similar confidence. Speaker matching can make mistakes with overlapping speech, similar voices, recordings or a changed microphone. Do not rely on it as proof of identity. Recognized commands enter task history and can be sent to Antigravity. Turn listening off before speaking private information.

#### Talking to Shadow

Try “Shadow, am I audible?” A recognized voice check gets a local “Yes, I can hear you.” Shadow can only confirm that it received your utterance. It cannot tell who heard you on another call or respond to audio it never received. A typed check explains how to test the mic. A voice check during a task leaves the task and any pending question intact.

Try “Shadow, how are you?”, “I'm nervous about college” or “Tell me a joke.” Continue while the answer panel is visible without repeating the wake word. Shadow answers common greetings locally and uses Antigravity for open-ended conversation, with up to three previous exchanges for context. A direct app launch or layout request becomes a separate desktop task limited to the named apps. Previous answers and document excerpts stay out of its action plan. Spoken output follows **Settings → Voice → Spoken answers**.

The included English intent classifier uses a local averaged perceptron with word and word-pair features. Rebuild its weights with `python scripts/train_conversation.py`. The script generates 10,000 unique synthetic training prompts across mic checks, conversation and desktop tasks, plus 1,000 separate synthetic evaluation prompts from the same templates. It uses no personal recordings or task history. These examples train the router only. Antigravity and speech recognition weights are unchanged. Synthetic results do not measure accuracy on real speakers. Ambiguous requests can still reach the desktop planner.

#### Desktop commands

**Arrange windows** by naming the apps and the layout. Try “Open WhatsApp and Spotify and place them side by side”, “Put Edge on the right and Notepad on the left”, “Stack Paint above Calculator”, or “Snap Notepad to the left”. You can also say this while a conversational answer is visible. A layout request starts a separate desktop task with only the current instruction.

Antigravity chooses the apps, order and layout. Shadow opens or restores the named windows, using the first window’s monitor and leaving the taskbar clear. It supports one window on half a screen or two to four distinct apps in columns, rows or a grid. Windows may enforce a minimum size. Shadow measures visible frame edges with the Windows Desktop Window Manager, adjusts the split when possible and verifies every window’s final position locally. This operation does not type shortcuts into apps or capture their contents. If the windows cannot fit, Shadow attempts to restore their previous placement and leaves newly opened apps running.

Press Ctrl+Space and describe the app, action and desired result. Click the status to see the current step. Open Timeline for recent tasks. Try these on Windows with English control labels.

- In Paint, hover over Brushes without clicking.
- In Calculator, clear the display, multiply eight by six with the mouse and check the result.
- Open Notepad and write a three-paragraph essay about the monsoon. Leave it unsaved.

Antigravity can compose a new draft for a selected application. Shadow uses Windows UI Automation to insert paragraphs in a blank, writable Edit or Document control and reads the text back, including line breaks. A document that exposes text without a writable ValuePattern can use a temporary plain-text paste via [pywin32](https://github.com/mhammond/pywin32) (PSF license). This fallback requires an empty or plain-text clipboard and can appear in clipboard history. It restores prior plain text if the clipboard has not changed. Rich clipboard contents block that fallback. Password fields, inaccessible custom canvases, nonempty multiline destinations and controls that do not expose readable text are unsupported. Each type action supports up to 4,000 characters. For simple writing requests, verified window focus and exact text readback can replace extra model reviews. Set `SHADOW_STRICT_VISION=1` to require video review at normal boundaries.

#### Keywords and spoken answers

Open [Settings](http://127.0.0.1:8000/settings), select **Add keyword**, enter a phrase such as “my timetable” and the full local file path, then save preferences. Links are stored in `%LOCALAPPDATA%\Shadow\keywords.json` on this PC. Edit or remove links in Settings. The file stays in place and Shadow reads it again for each request. Use text-based PDF, TXT, Markdown, CSV, DOCX or XLSX files up to 20 MB. Extraction is bounded to 24,000 characters, up to 30 PDF pages or the first five sheets with up to 500 rows and 40 columns per sheet. Image-only scans require separate OCR.

- “Check my timetable and summarize what classes I have today.” Shadow matches a whole phrase, uses the local date and weekday and asks Antigravity to answer from the linked text. A direct question with one explicit source avoids a separate model call to choose the file. Check complex table layouts against the original.
- “Open WhatsApp and check for any updates regarding today's class.” The Windows app must be signed in with Chats available. Shadow reuses a matching search and attempts to restore the previous search if it still owns the field. Shadow checks recent chat previews, accessible search results for a topic and the open conversation. It does not submit a message or open every conversation. Older, hidden, truncated and differently worded messages may be missed. Bringing WhatsApp forward may mark the active chat as read.
- “Check for cancelled classes for today.” Shadow opens the All chats list in English WhatsApp Desktop, clears any active search, and scrolls through recent individual and group conversations without entering a search term. It reads dated messages from today and yesterday, regardless of sender. Antigravity receives selected excerpts with chat names and dates to distinguish cancellations, corrections and postponements. Opening chats can mark them read and change your active conversation and scroll position. Scanning stops on focus loss or after 75 seconds, with limits of 40 list pages, 12 history pages per chat and 18,000 characters of excerpts. Shadow reports how many chats it checked. Archived chats, media, inaccessible or undated messages and unfamiliar wording can be missed. No match does not establish that classes are on.

Both features send bounded source text to Antigravity for a read-only answer. The configured redaction patterns cover selected identifiers only. Use files and conversations you are willing to share. Shadow checks that a supporting quote occurs in the source. This does not prove every interpretation. Task history includes the question and answer. Desktop answers appear in a dismissible panel and play aloud by default, even for typed questions. Use **Spoken answers** in Settings to switch to text only or the optional neural voice. With the microphone on, “Shadow, stop” dismisses the answer.

The default voice is [Supertone Supertonic 3](https://huggingface.co/Supertone/supertonic-3) (OpenRAIL model license), replacing Kokoro. Shadow uses the [sherpa-onnx INT8 export](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models) with English speech, preset 7 and five inference steps. On first launch with this voice selected, Shadow verifies a 129 MB download and loads it in the background. Windows SAPI via [comtypes](https://github.com/enthought/comtypes) (MIT) provides a lightweight alternative and speaks during installation. Both run locally. Existing Windows and text-only choices are preserved.

Shadow expands times and common abbreviations for speech while retaining the original text on screen. It prepares the next phrase while playing the current one. The button-free answer panel has a moving gold highlight. With listening enabled, say “pause”, “continue”, “repeat that slower”, “faster” or “stop”. Speed changes replay the visible answer from the beginning. A new command interrupts playback. Click the panel to dismiss it.

Antigravity chooses an ordered set of operations. Python activates the window, moves the pointer, clicks, types, scrolls, issues shortcuts or checks visible text. The model can request accessible control labels. If a control is missing, Antigravity can correct that target while preserving the other steps. It can replace an unsent keyboard shortcut with a mouse click or switch a failed click to the same button’s accessibility action. For a failed launch handoff it can refocus, restore a matching process window or click a unique running taskbar button. These bounded repairs never retry an uncertain side effect. Group-qualified labels such as `Player controls > Play` distinguish transport buttons from playlist cards, even when the window title changes with the song. A background monitor checks for focus changes during desktop input. Uncertain outcomes still pause to avoid repeating side effects. Commands, recent action summaries, feedback and selected control labels can reach Google and appear in local task history. Avoid sensitive data. The command bar records the foreground window before taking focus. When WhatsApp is active or explicitly requested, Shadow reads the open conversation from its visible composer. The current-chat target is checked again before input. A matching search highlight alone is insufficient.

Shadow first checks exact labels, process identity and control groups. If a requested item is off-screen, Shadow tries to reveal a unique exact match using Windows accessibility. For spelling errors and title variations, Shadow ranks nearby app names, titles, controls, visible files and tabs, and asks Antigravity to select from the observed candidates. It looks up the chosen label again before acting. Read-only WhatsApp searches can broaden a failed query. Recipient selection for sending never uses spelling correction. Ambiguous or unsafe matches can still pause. Only relevant matching labels should be exposed to the model, so keep sensitive apps and documents closed.

#### Live window video

On Windows, Shadow uses [windows-capture](https://github.com/NiiightmareXD/windows-capture) (MIT) with Windows Graphics Capture to monitor the bound window during execution. The stream follows the selected window handle and closes when the task stops, pauses, waits for a reply or finishes. [OpenCV](https://opencv.org/) processes motion and stability locally. Static windows may stop producing frames until something changes. A missing or invalid stream cannot verify an outcome. Disable automatic monitoring for new tasks in **Settings → Live window verification**.

The Antigravity CLI receives structured observations through JSON. Raw video stays in memory locally. Shadow combines motion statistics with Windows accessibility labels, focus checks, pointer hit tests and verified results. Exact app-focus and hover requests can finish on stable video plus matching native evidence. Set `SHADOW_STRICT_VISION=1` to require Antigravity review for these too. More complex actions receive model review at major transitions and completion. Shadow can wait, revise or stop if evidence is insufficient. A resumed review reconnects to the window without repeating its input.

**Privacy and limits** — WhatsApp identity checks use the header or welcome area. Update questions can send message excerpts to Antigravity as described above. Shadow excludes focused password fields. An explicit screen summary reads the active window using Windows OCR via [PyWinRT](https://github.com/pywinrt/pywinrt) and sends extracted text to Antigravity. Install the Windows OCR language pack for the text you want to read. Avoid sensitive content. Custom canvases without accessible labels may be harder to verify because Antigravity cannot directly inspect pixels. The default review model is `gemini-4-hydrogen-low` unless `ANTIGRAVITY_MODEL` is set.

Unspecified searches can use Google Search. For a request to open a site by name, Shadow checks the foreground site and visible browser tabs before searching. Antigravity receives visible result titles and domains, and can select a numbered result for navigation. Shadow checks the live link again, opens it in the browser and verifies the destination host and live window. An explicit intranet lookup can open an HTTPS host named `intranet.<domain>` on a private RFC 1918 network. Backend research fetches remain public-only.

Try “which chat is active?” with WhatsApp in front. Shadow displays the local answer while Antigravity checks structured evidence from the header or welcome area. A sidebar search result alone never identifies the active conversation.

Every new command goes to Antigravity, including identical requests and structured workspace tasks. The library can submit a command as fresh text. Saved steps, previous plans and other tasks’ feedback are excluded from planning.

Keep the target unobstructed. Shadow uses window titles and application processes to identify open apps, favoring the foreground or visible window. The cyan and violet arrow follows automated pointer motion and fades away without changing Windows cursor settings. Spotlight reports routine outcomes in the translucent bar. Clarifications appear as translucent subtitles with a notification sound. Speak the answer while listening, or tap the subtitle to turn on the microphone. Critical approvals require a deliberate click. Enter credentials directly in the destination app, never in Shadow. Ambiguous outcomes stop without automatic replay.

#### Send a personal WhatsApp message

Open the English Windows WhatsApp Desktop app, sign in and leave Chats accessible. In Spotlight (Ctrl+Space) type `Send hello to Alex on WhatsApp` or `WhatsApp Alex: Are you free at 5?` and press Enter. You can also use the dashboard command palette or an Agent task with no material, delivery channel or export selected.

To search without sending, try `Find Alex on WhatsApp`. For a document, specify the exact name, for example `Open notes.pdf from Alex on WhatsApp`. This requires one visible, uniquely named document button under a matching chat header. The viewer and file contents remain unverified.

**Explicit WhatsApp send commands can send immediately.** Use “draft” or “preview” to prepare text without sending. Shadow clicks the WhatsApp search field and checks the entered name. If keyboard clearing fails, it looks for the adjacent clear button and reacquires the search field. WhatsApp Desktop must expose a unique saved chat, an empty editor named for that recipient and one enabled Send control. Shadow checks the exact typed text before invoking Send once. It then looks for a new outgoing row with that exact message in the verified chat and reads the WhatsApp status. Sent, Delivered and Read are distinct. If the app cannot match the row and status it reports an unconfirmed send and never resubmits automatically. An existing draft is left untouched. Local history retains commands and drafts.

#### Workspace and document tasks


1. Run `python main.py` for the native UI and local workspace together. The `--dashboard` flag remains accepted; the workspace starts automatically for task history and dashboard controls. Do not also start another server on the same port.
2. Open **http://127.0.0.1:8000/agent**, paste an objective and source material, and choose an output. Antigravity plans the task even for concise summaries. Place authorized input documents in `logs/agent/incoming` and list their filenames in task preferences.
3. Uncheck the output options to leave the format open. Invalid model output can trigger replanning or pause the task.
4. Enable internet research per task and configure `BRAVE_SEARCH_API_KEY` for searching. Direct public source URLs can be selected by the planner without search credentials. No authenticated-page or OCR extraction is implemented.
5. Review sources, content, generated files, and limitations. Choose email or WhatsApp with an explicit address/number. Review the complete draft and attachments before approving. Missing configuration retains the draft and downloads.
6. Use Ctrl+Space on desktop or Ctrl+K on the web. The task workspace shows actions and observations. The library keeps old routines for reference.
7. Pause/cancel stops at a checkpoint; it cannot recall an in-flight operation. Resume a paused task, or provide clarification to revise a blocked strategy. An uncertain submission cannot be replayed automatically: inspect the actual provider or application before creating another task.

Full configuration, verification boundaries, and examples are in [docs/adaptive-agent.md](docs/adaptive-agent.md). The web app is a **single-user loopback workspace**, not an authenticated public service. Run one application process/worker per data directory.

---

## Dependencies and attribution

| Library | Role | License |
|---|---|---|
| `CustomTkinter` | Desktop interface | MIT |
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

## Verification

Run `cargo test --locked --manifest-path native/Cargo.toml` and `python scripts/check_island.py` after building the native app.

Run `python -m pytest tests -q` with pytest installed and `python scripts/check_native_ui.py` to check the native interface. Live microphone performance and third-party app behavior can vary.

## License

Shadow is available under the [MIT License](LICENSE). Third-party libraries, models, and services retain their own licenses and terms.
