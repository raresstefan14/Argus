<p align="center">
 <img src="assets/image.png" alt="Argus logo" width="180">
</p>

# Argus — Local Offline System Copilot

Diagnostic copilot that runs 100% locally: it reads CPU/RAM/process/network
connection data from your computer and uses a local LLM (through Ollama) to
explain what it sees in a style suited to you (cybersecurity / programmer /
student / nontechnical).

No data leaves your computer. The model runs on your own machine.

## 1. Install Ollama
Download it from https://ollama.com and install it (Windows/Mac/Linux).

Then download a model (recommended for regular laptops without a powerful GPU):
```bash
ollama pull llama3.2
```
(the model is about 2 GB and is fast enough on a CPU for this project)

## 2. Install the Python dependencies
```bash
pip install -r requirements.txt
```

## 3. Run the copilot
```bash
python main.py --persona student
```

Options:
- `--persona` → `cybersecurity`, `programmer`, `student`, or `nontechnical`
- `--model` → any model you downloaded in Ollama (default: `llama3.2`)
- `--save-report` → saves the raw JSON report locally, useful for debugging

Exemplu:
```bash
python main.py --persona cybersecurity --model llama3.2
```

## Project structure
```
collector.py       # Collects CPU, RAM, disk, process, and network connection data
personas.py         # The 4 explanation styles
ollama_client.py    # Sends the report to the local model and receives the diagnosis
main.py              # Entry point (CLI)
```

## What's next (roadmap, not implemented yet)
- [ ] NetScanner integration (port and service scanning on the local network) as a separate module
- [ ] Continuous background operation with alerts when something new or suspicious appears
- [ ] A simple graphical interface (instead of the command line)
- [ ] Automatic persona detection (instead of a manual flag), based on how the user
  asks questions
- [ ] A local database of known signatures/CVEs for offline cross-referencing

## Note about permissions
On some systems (especially Windows/macOS), reading per-process network connections
requires administrator privileges. If you see an "access denied" message, try running
with `sudo` (Linux/Mac) or as an administrator (Windows), or ignore it for now: the
rest of the report (CPU/RAM/processes) works without special privileges.
