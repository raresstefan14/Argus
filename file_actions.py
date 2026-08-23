"""
file_actions.py — Guarded file/app management: delete, move, install.

DESIGN PRINCIPLE: the AI model NEVER executes an action on its own. Every
action requires an explicit slash command typed by the user, a preview of
exactly what will happen, and a separate typed confirmation before anything
actually runs. Every executed action is logged locally so the user always
knows what was done and when.
"""

import os
import shutil
import subprocess
import json
import time
from pathlib import Path

LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "actions_log.json")

# Only these folders are allowed as targets for delete/move.
# NEVER add system folders (Windows, Program Files, System32, etc.) here.
SAFE_ROOTS = [
    os.path.join(os.path.expanduser("~"), "Desktop"),
    os.path.join(os.path.expanduser("~"), "Downloads"),
    os.environ.get("TEMP", os.path.join(os.path.expanduser("~"), "AppData", "Local", "Temp")),
]

# Always blocked, even if somehow nested under a safe root
BLOCKED_KEYWORDS = ["system32", "windows", "program files", "programdata", "\\users\\public"]


class ActionNotAllowed(Exception):
    pass


def _is_within_safe_root(path: str) -> bool:
    resolved = Path(path).resolve()
    for root in SAFE_ROOTS:
        try:
            resolved.relative_to(Path(root).resolve())
            return True
        except ValueError:
            continue
    return False


def _is_blocked(path: str) -> bool:
    lowered = str(Path(path).resolve()).lower()
    return any(kw in lowered for kw in BLOCKED_KEYWORDS)


def _log_action(action: str, details: dict) -> None:
    entries = []
    if os.path.exists(LOG_FILE):
        try:
            with open(LOG_FILE, "r", encoding="utf-8") as f:
                entries = json.load(f)
        except (json.JSONDecodeError, OSError):
            entries = []
    entries.append({"timestamp": time.strftime("%Y-%m-%d %H:%M:%S"), "action": action, **details})
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(entries[-200:], f, indent=2, ensure_ascii=False)


def get_recent_actions(n: int = 10) -> list:
    if not os.path.exists(LOG_FILE):
        return []
    try:
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            entries = json.load(f)
    except (json.JSONDecodeError, OSError):
        return []
    return entries[-n:]


def preview_delete(path: str) -> dict:
    """Validates and describes a delete request WITHOUT deleting anything."""
    if not os.path.exists(path):
        raise ActionNotAllowed(f"Path does not exist: {path}")
    if _is_blocked(path):
        raise ActionNotAllowed(f"Refusing to touch a protected system location: {path}")
    if not _is_within_safe_root(path):
        raise ActionNotAllowed(
            f"'{path}' is outside the allowed folders (Desktop, Downloads, Temp). "
            f"This tool will not delete anything outside those folders."
        )
    is_dir = os.path.isdir(path)
    size = None
    if not is_dir:
        try:
            size = os.path.getsize(path)
        except OSError:
            pass
    return {"path": os.path.abspath(path), "is_directory": is_dir, "size_bytes": size}


def execute_delete(path: str) -> dict:
    """Actually deletes. Only call after the user has explicitly confirmed."""
    preview = preview_delete(path)  # re-validate right before deleting
    try:
        if preview["is_directory"]:
            shutil.rmtree(path)
        else:
            os.remove(path)
    except Exception as e:
        _log_action("delete_failed", {"path": path, "error": str(e)})
        raise
    _log_action("delete", preview)
    return preview


def preview_move(src: str, dest: str) -> dict:
    if not os.path.exists(src):
        raise ActionNotAllowed(f"Source does not exist: {src}")
    if _is_blocked(src) or _is_blocked(dest):
        raise ActionNotAllowed("Refusing to touch a protected system location.")
    if not _is_within_safe_root(src) or not _is_within_safe_root(dest):
        raise ActionNotAllowed(
            "Both source and destination must be inside the allowed folders "
            "(Desktop, Downloads, Temp)."
        )
    return {"source": os.path.abspath(src), "destination": os.path.abspath(dest)}


def execute_move(src: str, dest: str) -> dict:
    preview = preview_move(src, dest)
    shutil.move(src, dest)
    _log_action("move", preview)
    return preview


def preview_install(package_name: str) -> dict:
    """Looks up a package via winget WITHOUT installing it."""
    try:
        result = subprocess.run(
            ["winget", "show", package_name],
            capture_output=True, text=True, timeout=20,
        )
    except FileNotFoundError:
        raise ActionNotAllowed("winget is not available on this system.")
    if result.returncode != 0 or not result.stdout.strip():
        raise ActionNotAllowed(f"No package found matching '{package_name}'.")
    return {"package": package_name, "info": result.stdout.strip()}


def execute_install(package_name: str) -> dict:
    preview_install(package_name)  # re-validate it exists right before installing
    result = subprocess.run(
        ["winget", "install", "--id", package_name, "--accept-package-agreements", "--accept-source-agreements"],
        capture_output=True, text=True, timeout=300,
    )
    outcome = {"package": package_name, "success": result.returncode == 0, "output": result.stdout[-1000:]}
    _log_action("install", outcome)
    return outcome
