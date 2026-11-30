"""
chat.py — Conversational Copilot (terminal chat mode).
Supports language selection: on startup you choose the language, or 'auto' to follow the language you type in.
"""

import sys
import requests as _requests  # only for startup health check

from export_pdf import generate_pdf_report
from file_actions import (
    ActionNotAllowed, preview_delete, execute_delete,
    preview_move, execute_move, preview_install, execute_install,
    get_recent_actions,
)
from memory import load_memory, add_note, remove_note
from settings import load_settings
from copilot_core import build_system_prompt, answer_message_stream, tool_status
from hardware_health import check_disk_health, check_battery_health, check_temperatures

OLLAMA_BASE_URL = "http://localhost:11434"

UI_OLLAMA_NOT_RUNNING = {
    "en": (
        "❌ Ollama isn't running.\n"
        "1. Make sure Ollama is installed: https://ollama.com/download\n"
        "2. Open the Ollama app (or run 'ollama serve' in a terminal)\n"
        "3. Run this program again."
    ),
    "ro": (
        "❌ Ollama isn't running.\n"
        "1. Make sure Ollama is installed: https://ollama.com/download\n"
        "2. Open the Ollama app (or run 'ollama serve' in a terminal)\n"
        "3. Run this program again."
    ),
}


def check_ollama_running() -> bool:
    try:
        r = _requests.get(OLLAMA_BASE_URL, timeout=2)
        return r.status_code == 200
    except _requests.exceptions.ConnectionError:
        return False
    except Exception:
        return False

def get_arg_value(flag, default=None):
    if flag in sys.argv:
        idx = sys.argv.index(flag)
        if idx + 1 < len(sys.argv):
            return sys.argv[idx + 1]
    return default


def print_health_report(disks: dict, battery: dict, temps: dict) -> None:
    """Afișează rezultatul din hardware_health.py ca text simplu, fără model."""
    print("  Disks:")
    if not disks.get("supported"):
        print(f"    unavailable ({disks.get('reason')})")
    for d in disks.get("disks", []):
        extras = [f"{label} {d[key]}{unit}" for key, label, unit in (
            ("wear_percent", "wear", "%"), ("temperature_c", "temp", "°C"), ("read_errors_total", "read errors", ""))
            if d.get(key) is not None]
        print(f"    {d['name']} ({d['media_type']}, {d['size_gb']} GB): {d['health_status']}"
              + (" — " + ", ".join(extras) if extras else ""))
    if disks.get("note"):
        print(f"    note: {disks['note']}")

    print("  Battery:")
    if not battery.get("supported"):
        print(f"    unavailable ({battery.get('reason')})")
    elif not battery.get("has_battery"):
        print("    no battery found")
    for b in battery.get("batteries", []):
        print(f"    {b['name']}: {b['full_charge_capacity_mwh']} of {b['design_capacity_mwh']} mWh design"
              f" — wear {b['wear_percent']}%")

    print("  Temperatures:")
    if not temps.get("supported"):
        print(f"    {temps.get('reason')}")
    for name, entries in temps.get("sensors", {}).items():
        for s in entries:
            print(f"    {s['label']}: {s['current_c']}°C")
    print()


def main():
    settings = load_settings()
    model = get_arg_value("--model", settings["model"])
    if not check_ollama_running():
        print(UI_OLLAMA_NOT_RUNNING.get("en"))
        input("\nPress Enter to exit...")
        return
    language = get_arg_value("--lang")

    if not language:
        language = input(
            "Which language should the copilot respond in? (e.g.: romanian, english, german, "
            f"french, or 'auto' to follow your language) [{settings['language']}]: "
        ).strip() or settings["language"]

    print(f"\n💬 Local Copilot — language: {language}. Type anything. 'exit' to close.")
    print("   (you can change language anytime by typing: /lang english)")
    print("   (/remember <text> to teach it a preference, /memory to list them, /forget <n> to remove one)")
    print("   (/export or /pdf to save the current diagnostic as a PDF report)")
    print("   (/health to check disks, battery and temperatures)")
    print("   (/delete <path>, /move <src> | <dst>, /install <package> then /confirm or /cancel; /log to see history)\n")

    system_content = build_system_prompt(language)
    history = [{"role": "system", "content": system_content}]
    pending_action = {"type": None, "data": None}

    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break

        if not user_input:
            continue
        if user_input.lower() in ("exit", "quit"):
            print("Goodbye!")
            break

        if user_input.lower().startswith("/remember "):
            note_text = user_input[10:].strip()
            add_note(note_text)
            system_content = build_system_prompt(language)
            history[0] = {"role": "system", "content": system_content}
            print(f"  (remembered: {note_text})\n")
            continue

        if user_input.lower() == "/memory":
            notes = load_memory()
            if not notes:
                print("  (no saved preferences yet — use /remember <text> to add one)\n")
            else:
                print("  Saved preferences:")
                for i, n in enumerate(notes):
                    print(f"    [{i}] {n['text']}  (added {n['added']})")
                print()
            continue

        if user_input.lower().startswith("/forget "):
            try:
                idx = int(user_input[8:].strip())
                remove_note(idx)
                system_content = build_system_prompt(language)
                history[0] = {"role": "system", "content": system_content}
                print(f"  (forgot note [{idx}])\n")
            except ValueError:
                print("  (usage: /forget <number>, see /memory for the list)\n")
            continue

        if user_input.lower().startswith("/delete "):
            target_path = user_input[8:].strip()
            try:
                preview = preview_delete(target_path)
                pending_action["type"] = "delete"
                pending_action["data"] = target_path
                kind = "folder" if preview["is_directory"] else f"{preview['size_bytes']} bytes"
                print(f"  About to delete: {preview['path']} ({kind})")
                print("  Type /confirm to proceed, or /cancel to abort.\n")
            except ActionNotAllowed as e:
                print(f"  Blocked: {e}\n")
            continue

        if user_input.lower().startswith("/move "):
            try:
                src_path, dest_path = user_input[6:].split("|")
                src_path, dest_path = src_path.strip(), dest_path.strip()
                preview = preview_move(src_path, dest_path)
                pending_action["type"] = "move"
                pending_action["data"] = (src_path, dest_path)
                print(f"  About to move: {preview['source']} -> {preview['destination']}")
                print("  Type /confirm to proceed, or /cancel to abort.\n")
            except ActionNotAllowed as e:
                print(f"  Blocked: {e}\n")
            except ValueError:
                print("  Usage: /move <source path> | <destination path>\n")
            continue

        if user_input.lower().startswith("/install "):
            package_name = user_input[9:].strip()
            try:
                preview = preview_install(package_name)
                pending_action["type"] = "install"
                pending_action["data"] = package_name
                print(f"  Package: {preview['name'] or 'unknown'} ({package_name})")
                print(f"  Version: {preview['version'] or 'unknown'}")
                print("  Type /confirm to install, or /cancel to abort.\n")
            except ActionNotAllowed as e:
                print(f"  Blocked: {e}\n")
            continue

        if user_input.lower() == "/confirm":
            if not pending_action["type"]:
                print("  Nothing pending to confirm.\n")
            elif pending_action["type"] == "delete":
                result = execute_delete(pending_action["data"])
                print(f"  Deleted: {result['path']}\n")
                pending_action["type"] = None
            elif pending_action["type"] == "move":
                src_path, dest_path = pending_action["data"]
                result = execute_move(src_path, dest_path)
                print(f"  Moved: {result['source']} -> {result['destination']}\n")
                pending_action["type"] = None
            elif pending_action["type"] == "install":
                result = execute_install(pending_action["data"])
                status = "succeeded" if result["success"] else "failed"
                print(f"  Install {status}.\n")
                pending_action["type"] = None
            continue

        if user_input.lower() == "/cancel":
            pending_action["type"] = None
            print("  Cancelled.\n")
            continue

        if user_input.lower() == "/health":
            print("  (checking hardware health...)")
            print_health_report(check_disk_health(), check_battery_health(), check_temperatures())
            continue

        if user_input.lower() in ("/actionlog", "/log"):
            recent = get_recent_actions(10)
            if not recent:
                print("  No actions logged yet.\n")
            else:
                for entry in recent:
                    print(f"  [{entry['timestamp']}] {entry['action']}: {entry.get('path') or entry.get('package') or entry.get('source', '')}")
                print()
            continue

        if user_input.lower().startswith("/lang "):
            language = user_input[6:].strip()
            system_content = build_system_prompt(language)
            history[0] = {"role": "system", "content": system_content}
            print(f"  (language changed to: {language})\n")
            continue

        started = False  # "Copilot: " apare la prima bucata de text, dupa liniile de status
        for kind, value in answer_message_stream(model, history, user_input):
            if kind == "text":
                if not started:
                    print("Copilot: ", end="")
                    started = True
                print(value, end="", flush=True)
            elif kind == "tool":
                print(f"  ({tool_status(value)})", flush=True)
            elif kind == "note":
                print(f"  ({value})", flush=True)
        print("\n")


if __name__ == "__main__":
    main()
