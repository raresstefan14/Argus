"""
settings.py — Setările utilizatorului, păstrate local în settings.json.
Valorile implicite de mai jos sunt cele folosite înainte de existența fișierului;
o valoare lipsă sau invalidă din fișier e înlocuită cu valoarea implicită.
"""

import json
import os
import re

SETTINGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")

DEFAULTS = {
    "model": "llama3.2",
    "language": "auto",
    "monitor_interval_minutes": 15,
    "notifications": True,
    # se ADAUGĂ la Desktop, Downloads, Temp (care rămân mereu); vezi file_actions.py
    "extra_allowed_folders": [],
    "history_retention_days": 30,
}

MODEL_PATTERN = re.compile(r"^[A-Za-z0-9._:/-]{1,100}$")
LANGUAGE_PATTERN = re.compile(r"^[A-Za-z][A-Za-z -]{0,39}$")


class SettingsError(ValueError):
    pass


def settings_exist() -> bool:
    return os.path.exists(SETTINGS_FILE)


def _check(key: str, value):
    """Returnează valoarea validată sau ridică SettingsError (mesajul e afișat utilizatorului)."""
    if key == "model":
        if not isinstance(value, str) or not MODEL_PATTERN.match(value):
            raise SettingsError("model: use an Ollama model name like llama3.2 or qwen2.5:7b")
    elif key == "language":
        if not isinstance(value, str) or not LANGUAGE_PATTERN.match(value):
            raise SettingsError("language: use a language name (e.g. english, romanian) or auto")
    elif key == "monitor_interval_minutes":
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 1440:
            raise SettingsError("monitor_interval_minutes: whole number between 1 and 1440")
    elif key == "notifications":
        if not isinstance(value, bool):
            raise SettingsError("notifications: true or false")
    elif key == "history_retention_days":
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 365:
            raise SettingsError("history_retention_days: whole number between 1 and 365")
    elif key == "extra_allowed_folders":
        if not isinstance(value, list) or not all(isinstance(p, str) for p in value):
            raise SettingsError("extra_allowed_folders: a list of folder paths")
    else:
        raise SettingsError(f"unknown setting: {key}")
    return value


def load_settings() -> dict:
    """Setările curente: valorile din settings.json peste cele implicite."""
    settings = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            stored = json.load(f)
    except (OSError, json.JSONDecodeError):
        return settings
    if not isinstance(stored, dict):
        return settings
    for key in DEFAULTS:
        if key in stored:
            try:
                settings[key] = _check(key, stored[key])
            except SettingsError:
                pass  # fișier editat greșit: rămâne valoarea implicită
    return settings


def save_settings(changes: dict) -> tuple:
    """Validează și salvează modificările. Returnează (setări, avertismente).
    Ridică SettingsError fără să salveze nimic dacă o valoare e invalidă."""
    from file_actions import validate_extra_folder  # import aici: file_actions citește setările

    if not isinstance(changes, dict):
        raise SettingsError("settings must be an object")
    settings = load_settings()
    warnings = []
    for key, value in changes.items():
        value = _check(key, value)
        if key == "extra_allowed_folders":
            folders = []
            for path in value:
                folder = validate_extra_folder(path)  # SettingsError pentru foldere interzise
                if folder in folders:
                    continue
                folders.append(folder)
                if folder not in settings["extra_allowed_folders"]:
                    warnings.append(
                        f"Added '{folder}': /delete and /move can now change files there (always after /confirm)."
                    )
            value = folders
        settings[key] = value

    tmp_file = SETTINGS_FILE + ".tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2, ensure_ascii=False)
    os.replace(tmp_file, SETTINGS_FILE)  # scriere atomică: nu rămâne un fișier pe jumătate
    return settings, warnings
