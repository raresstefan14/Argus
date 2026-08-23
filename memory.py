"""
memory.py — Persistent local memory: preferences/corrections you give the
copilot, saved between sessions. This is NOT real fine-tuning — the model itself
never changes; we just re-inject your notes into the system prompt each time you
start a new conversation, as if reminding it.
"""

import json
import os
from datetime import datetime

MEMORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "memory.json")
MAX_NOTES = 40  # to prevent the prompt from growing indefinitely


def load_memory() -> list:
    if not os.path.exists(MEMORY_FILE):
        return []
    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return []


def save_memory(notes: list) -> None:
    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        json.dump(notes, f, indent=2, ensure_ascii=False)


def add_note(text: str) -> list:
    notes = load_memory()
    notes.append({"text": text.strip(), "added": datetime.now().strftime("%Y-%m-%d %H:%M")})
    notes = notes[-MAX_NOTES:]
    save_memory(notes)
    return notes


def remove_note(index: int) -> list:
    notes = load_memory()
    if 0 <= index < len(notes):
        notes.pop(index)
        save_memory(notes)
    return notes


def format_memory_for_prompt(notes: list) -> str:
    if not notes:
        return ""
    lines = [f"- {n['text']}" for n in notes]
    return (
        "\n\n[USER PREFERENCES / CORRECTIONS — follow these consistently]\n"
        + "\n".join(lines)
    )
