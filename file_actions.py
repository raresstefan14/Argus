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
import re
import time
from pathlib import Path

from settings import load_settings, SettingsError

LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "actions_log.json")

# Only these folders (plus extra_allowed_folders from Settings) are allowed as targets for delete/move.
# NEVER add system folders (Windows, Program Files, System32, etc.) here.
DEFAULT_SAFE_ROOTS = [
    os.path.join(os.path.expanduser("~"), "Desktop"),
    os.path.join(os.path.expanduser("~"), "Downloads"),
    os.environ.get("TEMP", os.path.join(os.path.expanduser("~"), "AppData", "Local", "Temp")),
]

# Always blocked, even if somehow nested under a safe root.
# Daca lipseste o variabila de mediu, se foloseste calea implicita Windows.
BLOCKED_ROOTS = [
    os.environ.get("SystemRoot") or r"C:\Windows",
    os.environ.get("ProgramFiles") or r"C:\Program Files",
    os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)",
    os.environ.get("ProgramData") or r"C:\ProgramData",
    r"C:\Users\Public",
]


# Winget ID: litere, cifre, punct, minus, underscore; nu poate incepe cu "-" (ar fi citit ca optiune)
WINGET_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class ActionNotAllowed(Exception):
    pass


def _safe_roots() -> list:
    """Desktop, Downloads, Temp (mereu) + folderele adăugate în Settings."""
    return DEFAULT_SAFE_ROOTS + load_settings()["extra_allowed_folders"]


def validate_extra_folder(path: str) -> str:
    """Verifică un folder pe care utilizatorul vrea să-l adauge în Settings; returnează calea rezolvată.
    Refuză folderele de sistem și pe cele care le conțin (C:\\, C:\\Users, folderul utilizatorului)."""
    if not isinstance(path, str) or not path.strip():
        raise SettingsError("extra_allowed_folders: empty folder path")
    expanded = os.path.expandvars(os.path.expanduser(path.strip()))
    if not os.path.isabs(expanded) or not os.path.isdir(expanded):
        raise SettingsError(f"'{path}' is not an existing folder (use a full path like D:\\Projects)")
    resolved = Path(expanded).resolve()
    if _is_blocked(str(resolved)):
        raise SettingsError(f"'{resolved}' is a protected system location and cannot be allowed.")
    for protected in BLOCKED_ROOTS + [os.path.expanduser("~")]:
        try:
            Path(protected).resolve().relative_to(resolved)
        except ValueError:
            continue
        raise SettingsError(
            f"'{resolved}' is or contains '{protected}'; choose a more specific folder."
        )
    return str(resolved)


def _is_within_safe_root(path: str) -> bool:
    resolved = Path(path).resolve()
    for root in _safe_roots():
        try:
            resolved.relative_to(Path(root).resolve())
            return True
        except ValueError:
            continue
    return False


def _is_blocked(path: str) -> bool:
    resolved = Path(path).resolve()
    for root in BLOCKED_ROOTS:
        try:
            resolved.relative_to(Path(root).resolve())
            return True
        except ValueError:
            continue
    return False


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
            f"'{path}' is outside the allowed folders (Desktop, Downloads, Temp, plus any added in Settings). "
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
            "(Desktop, Downloads, Temp, plus any added in Settings)."
        )
    return {"source": os.path.abspath(src), "destination": os.path.abspath(dest)}


def execute_move(src: str, dest: str) -> dict:
    preview = preview_move(src, dest)
    shutil.move(src, dest)
    _log_action("move", preview)
    return preview


def preview_install(package_name: str) -> dict:
    """Looks up a package via winget WITHOUT installing it (exact ID match, same as install)."""
    if not WINGET_ID_PATTERN.fullmatch(package_name):  # match + $ ar accepta un "\n" final
        raise ActionNotAllowed(
            f"'{package_name}' is not a valid winget ID (allowed: letters, digits, '.', '-', '_')."
        )
    try:
        result = subprocess.run(
            ["winget", "show", "--id", package_name, "--exact"],
            capture_output=True, text=True, timeout=20,
        )
    except FileNotFoundError:
        raise ActionNotAllowed("winget is not available on this system.")
    if result.returncode != 0 or not result.stdout.strip():
        raise ActionNotAllowed(f"No package found matching '{package_name}'.")
    # shortcut: parseaza doar output-ul winget in engleza ("Found X [ID]", "Version: ..."), pe alta limba numele/versiunea raman None
    found = re.search(r"Found (.+?) \[(.+?)\]", result.stdout)
    version = re.search(r"^Version:\s*(.+?)\s*$", result.stdout, re.MULTILINE)
    if found and found.group(2).lower() != package_name.lower():
        raise ActionNotAllowed(f"winget returned a different package ({found.group(2)}) for '{package_name}'.")
    return {
        "package": package_name,
        "name": found.group(1) if found else None,
        "version": version.group(1) if version else None,
    }


def execute_install(package_name: str) -> dict:
    preview_install(package_name)  # re-validate it exists right before installing
    result = subprocess.run(
        ["winget", "install", "--id", package_name, "--exact", "--accept-package-agreements", "--accept-source-agreements"],
        capture_output=True, text=True, timeout=300,
    )
    outcome = {"package": package_name, "success": result.returncode == 0, "output": result.stdout[-1000:]}
    _log_action("install", outcome)
    return outcome
