"""
copilot_core.py — Shared prompt logic for chat.py (terminal) and app_api.py (desktop app):
base system prompt, system prompt building (language + memory), the [SYSTEM DATA] block,
and answering a message with Ollama tool calling (fallback: keyword detection).

Tools are READ-ONLY on purpose. Delete/move/install are NEVER tools: they stay
user-typed commands with /confirm (see file_actions.py).
"""

import json
from datetime import datetime

from collector import build_report
from analyzer import build_flags
from history import summary_for_period
from hardware_health import check_disk_health, check_battery_health, check_temperatures
from memory import load_memory, format_memory_for_prompt
from ollama_client import chat_completion_stream, ToolsNotSupported
from security_audit import (
    check_startup_programs, check_outdated_software, find_large_files, check_wifi_security,
    check_defender_firewall, check_recent_critical_events,
)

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
    "unusual, say that clearly; do not invent concerns. Treat reported disk-free space and other "
    "system measurements as verified readings; do not ask the user to check or re-check a value "
    "that is already provided. For PC specification questions, use only "
    "the hardware_specs fields in SYSTEM DATA; never guess missing models or specifications, "
    "and say when a value is unavailable."
)

TRIGGER_KEYWORDS = [
    "cpu", "ram", "memory", "process", "processes",
    "network", "connection", "check", "scan",
    "diagnostic", "system", "computer", "pc", "spec", "hardware", "processor", "graphics", "gpu",
    "disk", "storage", "free space",
    "slow", "virus", "trojan", "malware",
]


def needs_system_data(user_message: str) -> bool:
    msg = user_message.lower()
    return any(kw in msg for kw in TRIGGER_KEYWORDS)


def format_system_data(flags: dict) -> str:
    return "[SYSTEM DATA]\n" + json.dumps(flags, indent=2, ensure_ascii=False, default=str)


def build_system_prompt(language: str = "auto") -> str:
    """Promptul de baza + instructiunea de limba + notitele din memorie (citite la fiecare apel)."""
    if language.lower() == "auto":
        lang_instruction = "\n\nSpeak in the language the user writes in, adapting if they switch languages."
    else:
        lang_instruction = (
            f"\n\nALWAYS respond in language: {language}, regardless of the user's input language, "
            f"unless they explicitly ask to change it."
        )
    return BASE_SYSTEM_PROMPT_CORE + lang_instruction + format_memory_for_prompt(load_memory())


def get_system_report() -> dict:
    return build_flags(build_report())


# nume tool -> (functie, descriere pentru model, parametri acceptati {nume: descriere})
READ_ONLY_TOOLS = {
    "get_system_report": (get_system_report,
        "Live CPU, RAM, disk, running processes, network connections and hardware_specs, "
        "already checked by a rule-based analyzer. Use for any question about this computer's "
        "CURRENT state, performance, specs or suspicious activity.", {}),
    "check_startup_programs": (check_startup_programs,
        "List programs that start automatically with Windows.", {}),
    "check_outdated_software": (check_outdated_software,
        "List installed applications that have updates available (via winget). Slow: up to 30s.", {}),
    "find_large_files": (find_large_files,
        "Find the largest files (100 MB or more) in Downloads and Desktop, to free disk space.", {}),
    "check_wifi_security": (check_wifi_security,
        "Check the authentication type of the currently connected Wi-Fi network.", {}),
    "check_defender_firewall": (check_defender_firewall,
        "Check whether Windows Defender antivirus/real-time protection and Windows Firewall "
        "(Domain, Private, Public profiles) are turned on.", {}),
    "check_recent_critical_events": (check_recent_critical_events,
        "Critical and Error events from the Windows System and Application logs in the last 7 days, "
        "grouped by source and ID, with blue screens, unexpected shutdowns, app crashes and disk "
        "errors marked and explained in plain words. Use for crashes, restarts, freezes or "
        "'is something wrong with my PC'. Explain each finding simply, for a non-technical user.", {}),
    "check_disk_health": (check_disk_health,
        "Health status of each physical disk (SMART), plus wear %, temperature and read errors "
        "when available (those need administrator rights).", {}),
    "check_battery_health": (check_battery_health,
        "Laptop battery health: design capacity vs. current full-charge capacity and wear %.", {}),
    "check_temperatures": (check_temperatures,
        "CPU/hardware temperatures, if the system exposes them (usually unavailable on Windows).", {}),
    "summary_for_period": (summary_for_period,
        "PAST metrics recorded every 15 minutes (last 30 days): average and peak CPU, RAM, disk, "
        "suspicious connection count, and the processes most often in the top 5 by CPU. Use for "
        "questions about the past, e.g. 'why was my PC slow last night?'. Current local time: {now}.",
        {"start": "Period start, local time, format YYYY-MM-DD HH:MM",
         "end": "Period end, local time, format YYYY-MM-DD HH:MM"}),
}


def build_tools() -> list:
    """Definitiile de tools pentru Ollama; construite la fiecare mesaj ca modelul sa stie ora curenta."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M (%A)")
    return [
        {"type": "function", "function": {
            "name": name,
            "description": description.replace("{now}", now),
            "parameters": {
                "type": "object",
                "properties": {p: {"type": "string", "description": d} for p, d in params.items()},
                "required": list(params),
            },
        }}
        for name, (_func, description, params) in READ_ONLY_TOOLS.items()
    ]

# modele la care Ollama a refuzat tools; nota de fallback se afiseaza o singura data per model
_models_without_tools = set()


def run_tool(name: str, arguments: dict = None) -> str:
    """Executa un tool read-only si returneaza rezultatul ca bloc [SYSTEM DATA].
    Doar parametrii declarati ajung la functie; restul argumentelor de la model sunt ignorate."""
    entry = READ_ONLY_TOOLS.get(name)
    if entry is None:
        return f"Error: unknown tool '{name}'."
    func, _description, params = entry
    arguments = arguments or {}
    missing = [p for p in params if not arguments.get(p)]
    if missing:
        return f"Error: {name} needs: {', '.join(missing)}."
    try:
        return format_system_data(func(**{p: arguments[p] for p in params}))
    except Exception as e:
        return f"Error running {name}: {e}"


# Ce vede utilizatorul cat ruleaza un tool
TOOL_STATUS = {
    "get_system_report": "Checking running processes and system usage",
    "check_startup_programs": "Checking startup programs",
    "check_outdated_software": "Checking for software updates (this can take up to 30s)",
    "find_large_files": "Looking for large files",
    "check_wifi_security": "Checking Wi-Fi security",
    "check_defender_firewall": "Checking antivirus and firewall",
    "check_recent_critical_events": "Reading recent crashes and system errors",
    "check_disk_health": "Checking disk health",
    "check_battery_health": "Checking battery health",
    "check_temperatures": "Reading temperatures",
    "summary_for_period": "Looking through the usage history",
}


def tool_status(name: str) -> str:
    return TOOL_STATUS.get(name, f"Running {name}") + "..."


def answer_message_stream(model: str, history: list, user_message: str):
    """Generator: adauga mesajul in history si da evenimentele raspunsului pe masura ce vin:
      ("note", text)  doar la primul fallback pe un model fara tools,
      ("tool", nume)  inainte de a rula un tool (sau de a citi datele de sistem in fallback),
      ("text", bucata) din raspunsul final.
    La final (sau daca stream-ul e intrerupt) raspunsul primit e adaugat in history."""
    if model not in _models_without_tools:
        history.append({"role": "user", "content": user_message})
        reply = ""
        try:
            for kind, value in chat_completion_stream(model, history, tools=build_tools(), run_tool=run_tool):
                if kind == "text":
                    reply += value
                yield kind, value
        except ToolsNotSupported:
            # ridicat inainte de orice eveniment, deci in history e doar mesajul utilizatorului
            history.pop()
            _models_without_tools.add(model)
            yield "note", (f"Note: model '{model}' does not support tool calling, "
                           f"falling back to keyword detection.")
        else:
            return
        finally:
            if model not in _models_without_tools:
                history.append({"role": "assistant", "content": reply})

    if needs_system_data(user_message):
        yield "tool", "get_system_report"
        history.append({"role": "system", "content": format_system_data(get_system_report())})
    history.append({"role": "user", "content": user_message})
    reply = ""
    try:
        for kind, value in chat_completion_stream(model, history):
            reply += value
            yield kind, value
    finally:
        history.append({"role": "assistant", "content": reply})


def answer_message(model: str, history: list, user_message: str) -> tuple:
    """Varianta fara streaming: (reply, checked_system, note)."""
    reply, checked_system, note = "", False, None
    for kind, value in answer_message_stream(model, history, user_message):
        if kind == "text":
            reply += value
        elif kind == "tool":
            checked_system = True
        elif kind == "note":
            note = value
    return reply, checked_system, note
