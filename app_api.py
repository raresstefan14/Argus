"""
app_api.py — Local Flask API that exposes the copilot's existing functionality
(chat, system checks, memory) to a local frontend (the desktop app window).
This does NOT duplicate logic — it reuses the existing modules directly.
"""

import json
import os
import secrets
import subprocess
import sys
from datetime import datetime, timedelta
import threading
from flask import Flask, request, jsonify, abort, Response

from collector import build_report
from analyzer import build_flags, mood_from_flags
from ollama_client import chat_completion, list_models
import psutil
from memory import add_note
from history import get_range, summary_for_period
from settings import load_settings, save_settings, settings_exist, SettingsError
from copilot_core import build_system_prompt, answer_message, answer_message_stream, tool_status
from file_actions import (
    ActionNotAllowed, DEFAULT_SAFE_ROOTS, preview_delete, execute_delete,
    preview_move, execute_move, preview_install, execute_install,
    get_recent_actions,
)
from voice import start_recording, stop_recording_and_transcribe, speak_text

app = Flask(__name__, static_folder="assets", static_url_path="/assets")

# Token generat la pornire; doar pagina servita de "/" il primeste
API_TOKEN = secrets.token_urlsafe(32)
ALLOWED_HOSTS = ("127.0.0.1:5100", "localhost:5100")
ALLOWED_ORIGINS = tuple("http://" + h for h in ALLOWED_HOSTS)
MAX_CHAT_CHARS = 4000
MAX_NOTE_CHARS = 500

# In-memory conversation history for this running session
conversation_history = []
pending_action = {"type": None, "data": None}


def _new_history() -> list:
    """Conversatie noua, cu limba din Settings."""
    return [{"role": "system", "content": build_system_prompt(load_settings()["language"])}]


@app.before_request
def check_request_source():
    # Host blocheaza DNS rebinding (altfel o pagina straina ar putea citi tokenul din "/")
    if request.host not in ALLOWED_HOSTS:
        abort(403)
    origin = request.headers.get("Origin")
    if origin is not None and origin not in ALLOWED_ORIGINS:
        abort(403)
    if request.path.startswith("/api/"):
        if not secrets.compare_digest(request.headers.get("X-Argus-Token", ""), API_TOKEN):
            abort(403)


@app.route("/")
def index():
    html_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()
    return html.replace("__ARGUS_TOKEN__", API_TOKEN)


@app.route("/api/chat", methods=["POST"])
def chat():
    global conversation_history
    data = request.get_json(force=True)
    user_message = data.get("message", "")
    if not isinstance(user_message, str) or len(user_message) > MAX_CHAT_CHARS:
        return jsonify({"error": f"message must be text, max {MAX_CHAT_CHARS} characters"}), 400
    user_message = user_message.strip()
    model = data.get("model", load_settings()["model"])

    global pending_action

    if user_message.lower().startswith("/delete "):
        target_path = user_message[8:].strip()
        try:
            preview = preview_delete(target_path)
            pending_action["type"] = "delete"
            pending_action["data"] = target_path
            kind = "folder" if preview["is_directory"] else f"{preview['size_bytes']} bytes"
            return jsonify({"reply": f"About to delete: {preview['path']} ({kind}). Type /confirm to proceed, or /cancel to abort.", "checked_system": False})
        except ActionNotAllowed as e:
            return jsonify({"reply": f"Blocked: {e}", "checked_system": False})

    if user_message.lower().startswith("/move "):
        try:
            src_path, dest_path = user_message[6:].split("|")
            src_path, dest_path = src_path.strip(), dest_path.strip()
            preview = preview_move(src_path, dest_path)
            pending_action["type"] = "move"
            pending_action["data"] = (src_path, dest_path)
            return jsonify({"reply": f"About to move: {preview['source']} -> {preview['destination']}. Type /confirm to proceed, or /cancel to abort.", "checked_system": False})
        except ActionNotAllowed as e:
            return jsonify({"reply": f"Blocked: {e}", "checked_system": False})
        except ValueError:
            return jsonify({"reply": "Usage: /move <source path> | <destination path>", "checked_system": False})

    if user_message.lower().startswith("/install "):
        package_name = user_message[9:].strip()
        try:
            preview = preview_install(package_name)
            pending_action["type"] = "install"
            pending_action["data"] = package_name
            return jsonify({"reply": f"Package: {preview['name'] or 'unknown'} ({package_name})\nVersion: {preview['version'] or 'unknown'}\nType /confirm to install, or /cancel to abort.", "checked_system": False})
        except ActionNotAllowed as e:
            return jsonify({"reply": f"Blocked: {e}", "checked_system": False})

    if user_message.lower() == "/confirm":
        if not pending_action["type"]:
            return jsonify({"reply": "Nothing pending to confirm.", "checked_system": False})
        if pending_action["type"] == "delete":
            result = execute_delete(pending_action["data"])
            pending_action["type"] = None
            return jsonify({"reply": f"Deleted: {result['path']}", "checked_system": False})
        if pending_action["type"] == "move":
            src_path, dest_path = pending_action["data"]
            result = execute_move(src_path, dest_path)
            pending_action["type"] = None
            return jsonify({"reply": f"Moved: {result['source']} -> {result['destination']}", "checked_system": False})
        if pending_action["type"] == "install":
            result = execute_install(pending_action["data"])
            pending_action["type"] = None
            status = "succeeded" if result["success"] else "failed"
            return jsonify({"reply": f"Install {status}.", "checked_system": False})

    if user_message.lower() == "/cancel":
        pending_action["type"] = None
        return jsonify({"reply": "Cancelled.", "checked_system": False})

    if user_message.lower() in ("/log", "/actionlog"):
        recent = get_recent_actions(10)
        if not recent:
            return jsonify({"reply": "No actions logged yet.", "checked_system": False})
        lines = [f"[{e['timestamp']}] {e['action']}: {e.get('path') or e.get('package') or e.get('source', '')}" for e in recent]
        return jsonify({"reply": "\n".join(lines), "checked_system": False})

    if not conversation_history:
        conversation_history = _new_history()

    reply, checked_system, note = answer_message(model, conversation_history, user_message)
    if note:
        reply = f"({note})\n\n{reply}"
    return jsonify({"reply": reply, "checked_system": checked_system})


def _sse(event: dict) -> str:
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


@app.route("/api/chat/stream", methods=["POST"])
def chat_stream():
    """Raspunsul modelului ca Server-Sent Events: tool (ce ruleaza), text (bucati), note, done / error.
    Comenzile cu "/" (/delete, /confirm...) raman pe /api/chat."""
    global conversation_history
    data = request.get_json(force=True)
    user_message = data.get("message", "")
    if not isinstance(user_message, str) or len(user_message) > MAX_CHAT_CHARS:
        return jsonify({"error": f"message must be text, max {MAX_CHAT_CHARS} characters"}), 400
    user_message = user_message.strip()
    model = data.get("model", load_settings()["model"])
    if not conversation_history:
        conversation_history = _new_history()
    history = conversation_history  # generatorul ruleaza dupa ce functia s-a terminat

    def events():
        checked_system = False
        try:
            for kind, value in answer_message_stream(model, history, user_message):
                if kind == "tool":
                    checked_system = True
                    yield _sse({"type": "tool", "name": value, "label": tool_status(value)})
                else:
                    yield _sse({"type": kind, "content": value})
            yield _sse({"type": "done", "checked_system": checked_system})
        except Exception as e:
            yield _sse({"type": "error", "content": f"Error: {e}"})

    return Response(events(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/api/status", methods=["GET"])
def status():
    """Quick status check, used by the mascot to decide its state without a full chat turn."""
    report = build_report()
    flags = build_flags(report)
    return jsonify({"mood": mood_from_flags(flags), "flags": flags})


@app.route("/api/history", methods=["GET"])
def history():
    """Snapshot-urile din ultimele N ore (implicit 24) plus rezumatul lor."""
    hours = request.args.get("hours", "24")
    max_hours = load_settings()["history_retention_days"] * 24
    if not hours.isdigit() or not 1 <= int(hours) <= max_hours:
        return jsonify({"error": f"hours must be a whole number between 1 and {max_hours}"}), 400
    end = datetime.now()
    start = end - timedelta(hours=int(hours))
    return jsonify({"snapshots": get_range(start, end), "summary": summary_for_period(start, end)})


@app.route("/api/settings", methods=["GET"])
def get_settings():
    return jsonify({
        "settings": load_settings(),
        "first_run": not settings_exist(),
        "default_allowed_folders": DEFAULT_SAFE_ROOTS,
    })


@app.route("/api/settings", methods=["POST"])
def update_settings():
    try:
        settings, warnings = save_settings(request.get_json(force=True))
    except SettingsError as e:
        return jsonify({"error": str(e)}), 400
    if conversation_history:  # limba noua se aplica si conversatiei deschise
        conversation_history[0] = _new_history()[0]
    return jsonify({"settings": settings, "warnings": warnings})


@app.route("/api/setup/ollama", methods=["GET"])
def setup_ollama():
    """Pentru wizard: ruleaza Ollama si ce modele are instalate."""
    models = list_models()
    return jsonify({
        "running": models is not None,
        "models": models or [],
        "recommended": "llama3.2",  # ~2 GB, merge si pe un PC fara placa video
        "install_url": "https://ollama.com/download",
    })


def _monitor_running() -> bool:
    for proc in psutil.process_iter(["cmdline"]):
        try:
            if any(part.endswith("background_monitor.py") for part in (proc.info["cmdline"] or [])):
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return False


@app.route("/api/monitor/start", methods=["POST"])
def start_monitor():
    """Porneste background_monitor.py --tray (fara fereastra de consola), daca nu ruleaza deja."""
    if _monitor_running():
        return jsonify({"ok": True, "already_running": True})
    base_dir = os.path.dirname(os.path.abspath(__file__))
    subprocess.Popen(
        [sys.executable, os.path.join(base_dir, "background_monitor.py"), "--tray"],
        cwd=base_dir, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return jsonify({"ok": True, "already_running": False})


@app.route("/api/remember", methods=["POST"])
def remember():
    data = request.get_json(force=True)
    text = data.get("text", "")
    if not isinstance(text, str) or len(text) > MAX_NOTE_CHARS:
        return jsonify({"error": f"note must be text, max {MAX_NOTE_CHARS} characters"}), 400
    text = text.strip()
    if not text:
        return jsonify({"error": "empty note"}), 400
    add_note(text)
    return jsonify({"ok": True})


@app.route("/api/reset", methods=["POST"])
def reset_conversation():
    global conversation_history
    conversation_history = []
    return jsonify({"ok": True})


@app.route("/api/check-file", methods=["POST"])
def check_file():
    data = request.get_json(force=True)
    filename = data.get("filename", "unknown")
    claimed_ext = data.get("claimed_ext", "")
    detected_type = data.get("detected_type", "unknown")
    mismatch = data.get("mismatch", False)

    if detected_type.endswith("image"):
        return jsonify({
            "reply": (
                f"I received the {detected_type}. It is shown above, but the configured "
                "chat model only receives file metadata and cannot inspect image contents."
            )
        })

    global conversation_history
    if not conversation_history:
        conversation_history = _new_history()

    system_note = (
        f"[FILE CHECK]\nFilename: {filename}\nClaimed extension: {claimed_ext}\n"
        f"Actual detected file type (from file content, not extension): {detected_type}\n"
        f"Mismatch between extension and real content: {mismatch}"
        "\n\nImportant: 'unknown/unrecognized binary format' for a file whose extension "
        "suggests plain text (like .txt, .java, .py, .json, .csv, .md) is completely normal "
        "and NOT suspicious - plain text files don't have a distinctive byte signature. Only "
        "raise genuine concern for real extension/content mismatches (e.g. a file claiming to "
        "be an image or document but actually being an executable)."
    )
    conversation_history.append({"role": "system", "content": system_note})
    conversation_history.append({
        "role": "user",
        "content": f"I just dropped a file called '{filename}' onto you. Explain what you found and whether I should be concerned.",
    })
    reply = chat_completion(load_settings()["model"], conversation_history)
    conversation_history.append({"role": "assistant", "content": reply})

    return jsonify({"reply": reply})


@app.route("/api/check-folder", methods=["POST"])
def check_folder():
    data = request.get_json(force=True)
    folder_name = data.get("folder_name", "unknown")
    file_count = data.get("file_count", 0)
    truncated = data.get("truncated", False)
    type_breakdown = data.get("type_breakdown", {})
    mismatches = data.get("mismatches", [])

    global conversation_history
    if not conversation_history:
        conversation_history = _new_history()

    breakdown_str = "\n".join(f"  - {t}: {c}" for t, c in type_breakdown.items()) or "  (none)"
    mismatch_str = "\n".join(
        f"  - {m['path']} (claims .{m['claimed_ext']}, actually {m['detected_type']})"
        for m in mismatches
    ) or "  none"

    system_note = (
        f"[FOLDER CHECK]\nFolder: {folder_name}\nFiles scanned: {file_count}"
        f"{' (truncated at 200 files - folder has more)' if truncated else ''}\n"
        f"File types found:\n{breakdown_str}\n"
        f"Extension/content mismatches found:\n{mismatch_str}"
        "\n\nImportant: 'unknown/unrecognized binary format' for a file whose extension "
        "suggests plain text (like .txt, .java, .py, .json, .csv, .md) is completely normal "
        "and NOT suspicious - plain text files don't have a distinctive byte signature. Only "
        "raise genuine concern for real extension/content mismatches (e.g. a file claiming to "
        "be an image or document but actually being an executable)."
    )
    conversation_history.append({"role": "system", "content": system_note})
    conversation_history.append({
        "role": "user",
        "content": f"I just dropped a folder called '{folder_name}' onto you. Summarize what's in it and flag anything concerning.",
    })
    reply = chat_completion(load_settings()["model"], conversation_history)
    conversation_history.append({"role": "assistant", "content": reply})

    return jsonify({"reply": reply})


@app.route("/api/voice/start", methods=["POST"])
def voice_start():
    try:
        start_recording()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/voice/stop", methods=["POST"])
def voice_stop():
    try:
        text = stop_recording_and_transcribe()
        return jsonify({"text": text})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/voice/speak", methods=["POST"])
def voice_speak():
    data = request.get_json(force=True)
    text = data.get("text", "").strip()
    if not text:
        return jsonify({"error": "no text provided"}), 400
    threading.Thread(target=speak_text, args=(text,), daemon=True).start()
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5100, threaded=True)
