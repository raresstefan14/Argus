<p align="center">
 <img src="assets/image.png" alt="Argus logo" width="180">
</p>

# Argus — Local Offline System Copilot

[![tests](https://github.com/raresstefan14/Argus/actions/workflows/tests.yml/badge.svg)](https://github.com/raresstefan14/Argus/actions/workflows/tests.yml)

A privacy-first, fully offline AI copilot that watches your CPU, RAM, disk, running
processes, network connections and hardware, and explains what it sees in plain
language — adapted to who you are (student, programmer, cybersecurity specialist,
or someone with no technical background). Everything runs on your own machine via
a local LLM (Ollama). No data ever leaves your computer.

<p align="center">
 <img src="assets/screenshot.png" alt="Argus desktop app: chat, History charts and Settings" width="420">
</p>

## Features

### Chat that looks at your PC by itself
- **Conversational chat** in the terminal (`chat.py`) or the desktop app. It infers
  your technical level from the conversation and adapts its explanations, without
  asking you to pick a fixed profile
- **Tool calling** — the model decides on its own when to look at your system, by
  calling **read-only** tools: system report, startup programs, outdated software,
  large files, Wi-Fi security, Defender/Firewall status, recent crashes and critical
  events, disk/battery/temperature health, and the metrics history. Up to 5 tool
  calls per message. Models without tool support fall back automatically to keyword
  detection (with a one-time note)
- **Streaming answers** — text appears as the model writes it, with a short status
  line while a tool runs (*"Checking antivirus and firewall..."*)
- **Multi-language** — replies in the language you write in (`auto`, the default)
  or in a fixed language; switch anytime with `/lang <language>`
- **Persistent memory** — teach it preferences with `/remember`, list them with
  `/memory`, remove one with `/forget <n>`; they carry over between sessions

### Grounded diagnostics
- **Rule-based analyzer** (`analyzer.py`) — flags real issues (high CPU, high RAM,
  full disk, external network connections) *before* the LLM sees the data, so
  explanations name exact processes, PIDs and addresses instead of vague warnings
- **Baseline anomaly detection** — learns how much CPU each frequent process
  usually uses (last 7 days) and flags a process running far above its normal
  (mean + 3 standard deviations, and above 10%), so the model can say *"chrome
  usually uses 8%, now 60%"*. Turns on after 3 days of history; the fixed
  thresholds stay in place

### Security & maintenance audits (`security_audit.py`) — report only, nothing is changed
- **Startup programs** — executable path, digital signature and publisher, orphaned
  entries (executable no longer on disk), entries in Temp/AppData, and estimated
  boot impact (from Windows boot-performance events when present, otherwise from
  executable size)
- **Event log** — Critical and Error events from the System and Application logs
  (last 7 days), grouped by source, with blue screens, unexpected shutdowns, app
  crashes and disk errors marked and explained in plain words
- **Windows Defender and Firewall** status, **Wi-Fi security**, **outdated
  software** (via winget) and **large files** eating disk space

### Hardware health (`hardware_health.py`, `/health` in chat)
- Disk health (SMART status; wear, temperature and read errors when run as
  administrator), laptop battery wear (design vs. current full-charge capacity,
  via `powercfg`), and temperatures where the system exposes them (usually not on
  Windows)

### History and charts
- **Metrics history** (`history.py`) — the background monitor saves a snapshot
  (CPU, RAM, disk, top 5 processes, suspicious connection count) to a local SQLite
  file, `history.db`, and deletes data older than 30 days (configurable). Ask
  *"why was my PC slow last night?"* in chat
- **History panel** in the desktop app — CPU and RAM charts for the last 24 hours
  or 7 days, with hover details, average and peak; drawn locally, no external
  libraries

### Background monitor and tray
- **Background monitor** (`background_monitor.py`) — runs silently and sends a
  Windows notification only when something is worth noticing, without repeating
  the same alert
- **Tray icon** (`--tray`) — the mascot shows the state (idle / warning / alert,
  thinking during a check), with a menu to open Argus, check now, pause
  notifications for one hour, or quit

### Desktop app, settings and setup
- **Desktop app** (`desktop_app.py`) — a native window (pywebview) with streaming
  chat, system status, file/folder checks, voice input, and the History and
  Settings panels, served by a local Flask API (`app_api.py`) on `127.0.0.1:5100`
- **Settings** (`settings.py`, `settings.json`) — model, reply language, monitor
  interval, notifications, extra allowed folders and history retention, used by
  the chat, the desktop app, the one-shot report and the monitor
- **First-run wizard** — on first start the desktop app checks that Ollama is
  running (with the install link if not), lists your installed models (or
  recommends one), asks for the language, and can start the background monitor

### Also included
- **Guarded file/app actions** (`file_actions.py`) — `/delete`, `/move` and
  `/install`, always with a preview and a separate `/confirm` (see [Security](#security))
- **One-shot report** (`main.py`) — a quick, non-conversational diagnostic with a
  fixed explanation style (`--persona cybersecurity/programmer/student/nontechnical`)

## Recommended Ollama models

Argus works best with a model that supports **tool calling**:

| Model | Size | Notes |
|---|---|---|
| `qwen2.5:7b` | ~4.7 GB | Recommended: better explanations, supports tools |
| `llama3.2` | ~2 GB | Smaller and faster, fine on a CPU-only laptop, supports tools |

Other model families with tool support include `llama3.1`, `llama3.3`, `qwen3`,
`qwen2.5-coder`, `mistral`, `mistral-nemo`, `mistral-small`, `command-r`,
`granite3`, `hermes3` and `gpt-oss`. Models such as `gemma2`, `phi3`, `llama2` and
the original `llama3` do not support tools; Argus still works with them, using
keyword detection instead. To check any model, run `ollama show <model>` and look
for `tools` under **Capabilities**.

## Requirements

- Windows 10/11 (the audits and hardware checks use Windows tools; the chat and
  analyzer also run elsewhere)
- Python 3.10+
- [Ollama](https://ollama.com/download) installed and running locally, with a model
  pulled, for example:

```
ollama pull qwen2.5:7b
```

## Installation

```
pip install -r requirements.txt
```

## Usage

**Desktop app (recommended):**

```
python desktop_app.py
```

On first start (no `settings.json` yet) it opens the setup wizard; afterwards
everything can be changed from the **Settings** button.

**Terminal chat:**

```
python chat.py
```

| Command | What it does |
|---|---|
| `/lang <language>` | switch reply language |
| `/remember <text>` | teach it a preference |
| `/memory` | list saved preferences |
| `/forget <n>` | remove a saved preference |
| `/health` | check disks, battery and temperatures |
| `/delete <path>` / `/move <src> \| <dst>` / `/install <package>` | guarded file/app actions (then `/confirm` or `/cancel`) |
| `/log` | show recent file/app actions |
| `exit` | quit |

**One-shot report:**

```
python main.py --persona student --model llama3.2
```

**Background monitor:**

```
python background_monitor.py          # silent, notifications only
python background_monitor.py --tray   # with the mascot in the system tray
```

It records the metrics history (one snapshot every 15 minutes by default), so keep
it running if you want history charts and anomaly detection. The tray menu has
*Deschide Argus* (open the desktop app), *Verifică acum* (check now), *Pauză
notificări 1h* (pause notifications for one hour) and *Ieșire* (quit).
`install_background_task.bat` registers it to start at logon.

Settings are read by every part of Argus; `--model` and `--lang` on the command
line still override them.

## Security

- **Everything stays local.** Ollama, the API and all data (`settings.json`,
  `memory.json`, `history.db`, `actions_log.json`) live on your machine; nothing is
  sent to the internet.
- **Local API protected by a token.** The desktop app's API listens only on
  `127.0.0.1`. Every `/api/*` request needs a random token generated at each start
  and given only to the app's own page; requests from other websites are refused
  by Origin and Host checks (including DNS rebinding). Chat messages and memory
  notes have length limits.
- **The AI never acts on its own.** Tools exposed to the model are read-only.
  Deleting, moving and installing are never tools: they only run from a command
  you type (`/delete`, `/move`, `/install`), show a preview first, and need a
  separate `/confirm`. Every executed action is logged (`/log`).
- **File actions are fenced in.** `/delete` and `/move` only work inside Desktop,
  Downloads and Temp, plus folders you add in Settings. System folders (Windows,
  Program Files, ProgramData, Users\Public), a drive root and your whole user
  folder can never be added; paths are fully resolved, so `..` and links cannot
  escape an allowed folder.
- **Installs are exact.** `/install` only accepts valid winget IDs (letters,
  digits, `.`, `-`, `_`), and the preview and the install use the same
  `--id <id> --exact` package, showing its name and version before `/confirm`.
- **Audits only report.** Startup, event log, Defender/Firewall and hardware
  checks never disable or change anything.
- This is a personal diagnostic/advisory tool, not a replacement for real
  antivirus/EDR software.

## Tests

```
pip install -r requirements-dev.txt
python -m pytest tests
```

The tests cover the analyzer (thresholds, connections, baseline), file action
safety (`..`, links, protected folders, `/install` names) and the local API
(token, Origin, Host). They use temporary copies of `settings.json` and
`history.db`, mock Ollama and winget, and never delete, move or install anything
real. They run on every push and pull request (see the badge above).

## Project structure

```
collector.py          # gathers CPU/RAM/disk/process/network data
analyzer.py           # rule-based flagging + baseline anomalies (before the LLM sees anything)
copilot_core.py       # shared system prompt, read-only tools, streaming, keyword fallback
ollama_client.py      # talks to the local Ollama server (tool calling, streaming)
chat.py               # terminal chat
main.py               # one-shot report
personas.py           # explanation styles for the one-shot report
memory.py             # persistent user preferences
security_audit.py     # startup programs, event log, Defender/Firewall, Wi-Fi, winget, large files
hardware_health.py    # disk, battery and temperature checks
history.py            # SQLite metrics history, period summaries, process baselines
background_monitor.py # background watchdog, notifications, tray icon
settings.py           # settings.json
file_actions.py       # guarded delete/move/install
app_api.py            # local Flask API for the desktop app
desktop_app.py        # native desktop window (pywebview)
app.html              # desktop app UI (chat, History, Settings, setup wizard)
voice.py              # voice input/output for the desktop app
export_pdf.py         # PDF report generation (not wired into chat/app yet)
tests/                # pytest tests
```

## Roadmap

- [x] Tool calling with read-only tools
- [x] Streaming answers
- [x] Metrics history with CPU/RAM charts
- [x] Per-process baseline anomaly detection
- [x] Hardware health (disk, battery, temperatures)
- [x] Event log and startup program audits
- [x] System tray icon with mascot states
- [x] First-run setup wizard
- [x] Settings UI (instead of editing JSON/env vars directly)
- [x] Automated tests and CI
- [ ] Animated tray mascot
- [ ] PDF export from chat and the desktop app (`/export`)
- [ ] Camera/microphone permission check in chat and the desktop app
- [ ] Standalone `.exe` packaging polish

## License

MIT
