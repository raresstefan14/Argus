"""
app_api.py — Local Flask API that exposes the copilot's existing functionality
(chat, system checks, memory) to a local frontend (the desktop app window).
This does NOT duplicate logic — it reuses the existing modules directly.
"""

import json
import os
from flask import Flask, request, jsonify, send_from_directory

from collector import build_report
from analyzer import build_flags
from ollama_client import chat_completion
from memory import load_memory, add_note, format_memory_for_prompt

app = Flask(__name__, static_folder="assets", static_url_path="/assets")

BASE_SYSTEM_PROMPT_CORE = (
    "You are a local computer diagnostic copilot, speaking naturally with the user, "
    "like a skilled colleague, not an automated report.\n\n"
    "You don't have a fixed user profile - figure out from the conversation who the "
    "person is (e.g. student, programmer, cybersecurity specialist, or someone with no "
    "technical background) and AUTOMATICALLY adjust the technical depth of your "
    "explanations as you learn more, without explicitly asking unless it's really needed.\n\n"
    "When you receive a block labeled '[SYSTEM DATA]', discuss ONLY what appears there - "
    "do not invent processes, connections, or risks that aren't in the data. Name exact "
    "process names, PIDs, or IP addresses from the data, never generically. If the data "
    "shows nothing unusual, say so clearly, don't invent worries."
)

TRIGGER_KEYWORDS = [
    "cpu", "ram", "memory", "process", "network", "connection",
    "check", "scan", "diagnostic", "system", "computer",
    "slow", "virus", "trojan", "malware",
]

# In-memory conversation history for this running session
conversation_history = []


def needs_system_data(message: str) -> bool:
    msg = message.lower()
    return any(kw in msg for kw in TRIGGER_KEYWORDS)


def build_system_prompt():
    memory_notes = load_memory()
    return BASE_SYSTEM_PROMPT_CORE + format_memory_for_prompt(memory_notes)


@app.route("/")
def index():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "app.html")


@app.route("/api/chat", methods=["POST"])
def chat():
    global conversation_history
    data = request.get_json(force=True)
    user_message = data.get("message", "").strip()
    model = data.get("model", "llama3.2")

    if not conversation_history:
        conversation_history = [{"role": "system", "content": build_system_prompt()}]

    checked_system = False
    if needs_system_data(user_message):
        report = build_report()
        flags = build_flags(report)
        conversation_history.append({
            "role": "system",
            "content": "[SYSTEM DATA]\n" + json.dumps(flags, indent=2, default=str),
        })
        checked_system = True

    conversation_history.append({"role": "user", "content": user_message})
    reply = chat_completion(model, conversation_history)
    conversation_history.append({"role": "assistant", "content": reply})

    return jsonify({"reply": reply, "checked_system": checked_system})


@app.route("/api/status", methods=["GET"])
def status():
    """Quick status check, used by the mascot to decide its state without a full chat turn."""
    report = build_report()
    flags = build_flags(report)
    high_cpu = flags.get("high_cpu_processes", [])
    external = flags.get("external_connections", [])
    mem_warn = flags.get("memory_warning")
    disk_warn = flags.get("disk_warning")

    if flags.get("nothing_flagged"):
        mood = "ok"
    elif high_cpu or mem_warn or disk_warn:
        mood = "alert"
    elif external:
        mood = "warning"
    else:
        mood = "ok"
    return jsonify({"mood": mood, "flags": flags})


@app.route("/api/remember", methods=["POST"])
def remember():
    data = request.get_json(force=True)
    text = data.get("text", "").strip()
    if not text:
        return jsonify({"error": "empty note"}), 400
    add_note(text)
    return jsonify({"ok": True})


@app.route("/api/reset", methods=["POST"])
def reset_conversation():
    global conversation_history
    conversation_history = []
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(port=5100)
