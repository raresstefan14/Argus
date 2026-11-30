<p align="center">
 <img src="assets/image.png" alt="Argus logo" width="180">
</p>



# Argus — Local Offline System Copilot

A privacy-first, fully offline AI copilot that watches your CPU, RAM, disk, running
processes, and network connections, and explains what it sees in plain language —
adapted to who you are (student, programmer, cybersecurity specialist, or someone
with no technical background). Everything runs on your own machine via a local
LLM (Ollama). No data ever leaves your computer.

## Features

- **Conversational chat mode** (`chat.py`) — talk to it naturally in the terminal;
  it infers your technical level from the conversation and adapts explanations
  automatically, without asking you to pick a fixed profile. Answers stream in as
  the model writes them, with a short status line while a tool runs
- **Multi-language support** — pick the reply language at startup (default:
  English), or switch anytime mid-conversation with `/lang <language>`
- **Persistent memory** — teach it preferences or corrections with `/remember`,
  list them with `/memory`, remove one with `/forget <n>`; these carry over
  between sessions, without any real model fine-tuning
- **Grounded diagnostics** — a rule-based analyzer (`analyzer.py`) flags real
  issues (high CPU, high RAM, high disk usage, external network connections)
  *before* the LLM ever sees the data, so explanations stay specific and don't
  hallucinate vague warnings
- **Tool calling** — in chat mode and the desktop app, the model decides on its
  own when to look at your system, by calling read-only tools (system report,
  startup programs, outdated software, large files, Wi-Fi security,
  Defender/Firewall status, recent crashes and critical events, disk/battery/temperature
  health, metrics history). Delete, move and install are never tools: they
  stay commands you type, with `/confirm`. Models without tool support fall
  back automatically to keyword detection
- **One-shot report mode** (`main.py`) — a quick, non-conversational diagnostic
  with a fixed explanation style (`--persona cybersecurity/programmer/student/
  nontechnical`)
- **Security & maintenance audits** (`security_audit.py`) — outdated software
  (via winget), Wi-Fi security, camera/microphone app permissions, startup
  programs, Windows Defender/Firewall status, and large files eating disk space.
  Startup programs show the executable path, digital signature and publisher,
  orphaned entries (executable no longer on disk), entries in Temp/AppData, and
  an estimated boot impact (from Windows boot-performance events when present,
  otherwise from executable size). Recent critical events (last 7 days, System
  and Application logs) are grouped by source, with blue screens, unexpected
  shutdowns, app crashes and disk errors marked and explained in plain words.
  These checks only report: nothing is disabled or changed
- **Hardware health** (`hardware_health.py`, `/health` in chat) — disk health
  (SMART status; wear, temperature and read errors when run as administrator),
  laptop battery wear (design vs. current full-charge capacity, via `powercfg`),
  and temperatures where the system exposes them (usually not on Windows)
- **Background monitoring** (`background_monitor.py`) — runs silently and sends
  a Windows toast notification only when something is actually worth noticing,
  avoiding repeat alerts for the same issue. With `--tray` it shows the mascot
  in the system tray (idle / warning / alert, thinking during a check)
- **Metrics history** (`history.py`) — every background monitor run saves a
  snapshot (CPU, RAM, disk, top 5 processes by CPU, suspicious connection
  count) to a local SQLite file, `history.db`; data older than 30 days (configurable
  in Settings) is deleted automatically. Ask things like *"why was my PC slow last night?"* in
  chat, or read it from the desktop app's API at `/api/history?hours=24`
- **PDF export** (`/export` or `/pdf`) — save the current diagnostic (system
  overview, flagged issues, and the copilot's explanation) as a shareable PDF
- **Desktop app** (`desktop_app.py`) — opens Argus in a native window
  (pywebview) with the `app.html` UI: streaming chat, system status, file/folder
  checks, voice input, a History panel (CPU/RAM charts for 24 hours / 7 days) and
  a Settings panel, served by a local Flask API (`app_api.py`) on
  `127.0.0.1:5100` that reuses the existing modules. The API only answers the
  app's own page (per-run token, Origin and Host checks)
- **Settings & first-run wizard** (`settings.py`) — model, reply language,
  monitor interval, notifications, extra allowed folders and history retention,
  stored locally in `settings.json`. On first start the desktop app walks you
  through checking Ollama, picking a model, the language, and optionally starting
  the background monitor
- **Guarded file/app actions** (`file_actions.py`) — `/delete`, `/move`, and
  `/install` always show a preview and require a separate `/confirm` step,
  restricted to your Desktop, Downloads, and Temp folders (plus folders you add in
  Settings), and logged locally
  with `/log`. The AI model never executes an action on its own.

## Requirements

- Python 3.10+
- [Ollama](https://ollama.com/download) installed and running locally
- A pulled model, for example:

ollama pull qwen2.5:7b

  (a smaller/faster option is `llama3.2`, about 2 GB, good enough for basic use
  on a CPU-only machine)

  Both recommended models support **tool calling**. Other model families that
  support it include `llama3.1`, `llama3.3`, `qwen3`, `qwen2.5-coder`,
  `mistral`, `mistral-nemo`, `mistral-small`, `command-r`, `granite3`,
  `hermes3` and `gpt-oss`. Models such as `gemma2`, `phi3`, `llama2` and the
  original `llama3` do not; with them Argus still works, using keyword
  detection instead (it prints a one-time note). To check any model:

ollama show <model>

  and look for `tools` under **Capabilities**.

## Installation

pip install -r requirements.txt

For development (tests): `pip install -r requirements-dev.txt`


## Usage

**Conversational mode (recommended):**

python chat.py

You'll be asked to pick a reply language, then you can just talk to it
normally. Some useful commands:

| Command | What it does |
|---|---|
| `/lang <language>` | switch reply language |
| `/remember <text>` | teach it a preference |
| `/memory` | list saved preferences |
| `/forget <n>` | remove a saved preference |
| `/export` or `/pdf` | save current diagnostic as a PDF |
| `/delete <path>` / `/move <src> \| <dst>` / `/install <package>` | guarded file/app actions (requires `/confirm`) |
| `/log` | show recent file/app actions |
| `/health` | check disks, battery and temperatures |
| `exit` | quit |

**One-shot report mode:**

python main.py --persona student --model llama3.2


**Background monitor (silent, notifies only when needed):**

python background_monitor.py

It also records the metrics history (one snapshot every 15 minutes by default,
configurable in Settings), so keep it running if you want to ask about past
slowdowns. To see it in the system tray instead:

python background_monitor.py --tray

The tray menu has *Deschide Argus* (open the desktop app), *Verifică acum* (check
now), *Pauză notificări 1h* (pause notifications for one hour) and *Ieșire* (quit).


**Desktop app:**

python desktop_app.py

On first start (no `settings.json` yet) it opens the setup wizard; afterwards
everything can be changed from the Settings button. Settings are read by the
terminal chat, the one-shot report and the background monitor too; `--model`
and `--lang` on the command line still override them.

## Tests

pip install -r requirements-dev.txt
python -m pytest tests

The tests use temporary copies of `settings.json` and `history.db`, mock Ollama
and winget, and never delete, move or install anything real.

## Project structure

collector.py # gathers CPU/RAM/disk/process/network data
analyzer.py # rule-based flagging (before the LLM sees anything)
personas.py # explanation styles for one-shot mode
memory.py # persistent user preferences
ollama_client.py # talks to the local Ollama server
chat.py # main conversational entry point
copilot_core.py # shared system prompt, read-only tools, tool-calling/keyword fallback
main.py # one-shot report entry point
security_audit.py # Windows-native security/maintenance checks
hardware_health.py # read-only disk, battery and temperature checks
background_monitor.py # silent background watchdog + notifications
history.py # local SQLite metrics history (30 days) + period summaries
settings.py # settings.json: model, language, monitor, folders, retention
export_pdf.py # PDF report generation
app_api.py # local Flask API used by the desktop app
desktop_app.py # native desktop window (pywebview)
app.html # desktop app UI
file_actions.py # guarded delete/move/install
tests/ # pytest tests (analyzer, file actions, local API)


## Legal & safety notes

- File actions (`/delete`, `/move`) are restricted to Desktop, Downloads, and
  Temp, plus folders you add in Settings (never system folders, a drive root or
  your whole user folder), and always require an explicit `/confirm` after a
  preview.
- This is a personal diagnostic/advisory tool, not a replacement for real
  antivirus/EDR software.

## Roadmap

- [x] System tray icon with mascot states (`background_monitor.py --tray`; not animated yet)
- [x] First-run setup wizard
- [ ] Standalone `.exe` packaging polish
- [x] Settings UI (instead of editing JSON/env vars directly)

## License

MIT
