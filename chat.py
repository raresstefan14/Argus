"""
chat.py — Conversational Copilot (terminal chat mode).
Supports language selection: on startup you choose the language, or 'auto' to follow the language you type in.
"""

import sys
import json
import requests as _requests  # only for startup health check

from collector import build_report
from analyzer import build_flags
from export_pdf import generate_pdf_report
from file_actions import (
    ActionNotAllowed, preview_delete, execute_delete,
    preview_move, execute_move, preview_install, execute_install,
    get_recent_actions,
)
from memory import load_memory, add_note, remove_note, format_memory_for_prompt
from ollama_client import chat_completion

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

BASE_SYSTEM_PROMPT_CORE = (
    "You are a local computer diagnostic copilot who speaks naturally with the user, "
    "like a knowledgeable colleague, not like an automated report.\n\n"
    "You do not have a fixed user profile — infer from the conversation who the person is "
    "(for example: student, programmer, cybersecurity specialist, or someone without technical experience) "
    "and AUTOMATICALLY adapt the technical level of your explanations as you learn more, "
    "without asking for that explicitly unless needed. If the information really matters for how "
    "you should answer and you do not yet know it, you may briefly ask who the user is.\n\n"
    "When you receive a block labeled '[SYSTEM DATA]', discuss ONLY what appears there — do not "
    "invent processes, connections, or risks that are not in the data. Name exactly the processes, "
    "PIDs, or IP addresses in the data, never generic (\"some processes\"). If the data shows nothing "
    "unusual, say that clearly; do not invent concerns."
)

TRIGGER_KEYWORDS = [
    "cpu", "ram", "memory", "process", "processes",
    "network", "connection", "check", "scan",
    "diagnostic", "system", "computer", "pc",
    "slow", "virus", "trojan", "malware",
]


def needs_system_data(user_message: str) -> bool:
    msg = user_message.lower()
    return any(kw in msg for kw in TRIGGER_KEYWORDS)


def format_system_data(flags: dict) -> str:
    return "[SYSTEM DATA]\n" + json.dumps(flags, indent=2, ensure_ascii=False, default=str)


def get_arg_value(flag, default=None):
    if flag in sys.argv:
        idx = sys.argv.index(flag)
        if idx + 1 < len(sys.argv):
            return sys.argv[idx + 1]
    return default


def build_system_prompt(language: str) -> str:
    if language.lower() == "auto":
        lang_instruction = "\n\nSpeak in the language the user writes in, adapting if they switch languages."
    else:
        lang_instruction = (
            f"\n\nALWAYS respond in language: {language}, regardless of the user's input language, "
            f"unless they explicitly ask to change it."
        )
    return BASE_SYSTEM_PROMPT_CORE + lang_instruction


def main():
    model = get_arg_value("--model", "llama3.2")
    if not check_ollama_running():
        print(UI_OLLAMA_NOT_RUNNING.get("en"))
        input("\nPress Enter to exit...")
        return
    language = get_arg_value("--lang")

    if not language:
        language = input(
            "Which language should the copilot respond in? (e.g.: romanian, english, german, "
            "french, or 'auto' to follow your language) [auto]: "
        ).strip() or "en"

    print(f"\n💬 Local Copilot — language: {language}. Type anything. 'exit' to close.")
    print("   (you can change language anytime by typing: /lang english)")
    print("   (/remember <text> to teach it a preference, /memory to list them, /forget <n> to remove one)")
    print("   (/export or /pdf to save the current diagnostic as a PDF report)")
    print("   (/delete <path>, /move <src> | <dst>, /install <package> then /confirm or /cancel; /log to see history)\n")

    memory_notes = load_memory()
    system_content = build_system_prompt(language) + format_memory_for_prompt(memory_notes)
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
            system_content = build_system_prompt(language) + format_memory_for_prompt(load_memory())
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
                system_content = build_system_prompt(language) + format_memory_for_prompt(load_memory())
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
                print(f"  Found package: {package_name}")
                print(preview["info"][:400])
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
            system_content = build_system_prompt(language) + format_memory_for_prompt(load_memory())
            history[0] = {"role": "system", "content": system_content}
            print(f"  (language changed to: {language})\n")
            continue

        if needs_system_data(user_input):
            print("  (checking system...)")
            report = build_report()
            flags = build_flags(report)
            history.append({"role": "system", "content": format_system_data(flags)})

        history.append({"role": "user", "content": user_input})

        reply = chat_completion(model, history)
        print(f"Copilot: {reply}\n")

        history.append({"role": "assistant", "content": reply})


if __name__ == "__main__":
    main()
