"""
background_monitor.py — Runs silently in the background (no window) and notifies
you via a Windows toast notification only when something is actually worth
noticing (high CPU, high RAM, new external connections). Does not open any
chat window — it's a quiet watchdog.

Recommended: run with pythonw.exe (no console window), either manually or as
a scheduled task at logon (see install_background_task.bat).
"""

import time
import json
import os
import hashlib

from collector import build_report
from analyzer import build_flags
from history import save_snapshot

try:
    from plyer import notification
    NOTIFICATIONS_AVAILABLE = True
except ImportError:
    NOTIFICATIONS_AVAILABLE = False

CHECK_INTERVAL_SECONDS = 15 * 60  # 15 minutes
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "monitor_state.json")


def _flags_signature(flags: dict) -> str:
    """A short hash summarizing the current state, so we don't notify
    repeatedly for the exact same issue."""
    relevant = {
        "high_cpu": sorted([p["name"] for p in flags.get("high_cpu_processes", [])]),
        "external": sorted([c["remote"] for c in flags.get("external_connections", [])]),
        "mem": flags.get("memory_warning"),
        "disk": flags.get("disk_warning"),
    }
    return hashlib.sha256(json.dumps(relevant, sort_keys=True).encode()).hexdigest()


def _load_last_signature() -> str:
    if not os.path.exists(STATE_FILE):
        return ""
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f).get("last_signature", "")
    except (json.JSONDecodeError, OSError):
        return ""


def _save_last_signature(sig: str) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump({"last_signature": sig, "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}, f)


def _build_notification_text(flags: dict) -> str:
    parts = []
    if flags.get("memory_warning"):
        parts.append(f"RAM at {flags.get('memory_used_percent')}%")
    if flags.get("disk_warning"):
        parts.append(f"Disk at {flags.get('disk_used_percent')}%")
    high_cpu = flags.get("high_cpu_processes", [])
    if high_cpu:
        names = ", ".join(p["name"] for p in high_cpu[:3])
        parts.append(f"High CPU: {names}")
    external = flags.get("external_connections", [])
    if external:
        parts.append(f"{len(external)} external connections")
    return " | ".join(parts) if parts else ""


def notify(title: str, message: str) -> None:
    if NOTIFICATIONS_AVAILABLE:
        try:
            notification.notify(title=title, message=message, timeout=8, app_name="Local Copilot")
            return
        except Exception:
            pass
    # Fallback: PowerShell toast if plyer isn't available or fails
    import subprocess
    ps_script = (
        '[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, '
        'ContentType = WindowsRuntime] > $null; '
        '$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('
        '[Windows.UI.Notifications.ToastTemplateType]::ToastText02); '
        f'$xml.GetElementsByTagName("text")[0].AppendChild($xml.CreateTextNode("{title}")) > $null; '
        f'$xml.GetElementsByTagName("text")[1].AppendChild($xml.CreateTextNode("{message}")) > $null; '
        '$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); '
        '[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("Local Copilot")'
        '.Show($toast)'
    )
    try:
        subprocess.run(["powershell", "-Command", ps_script], timeout=10, capture_output=True)
    except Exception:
        pass


def run_once() -> dict:
    """A single check — also useful for manual testing."""
    report = build_report()
    flags = build_flags(report)
    try:
        save_snapshot(report, flags)
    except Exception as e:
        # istoricul nu trebuie să oprească monitorul (ex: history.db blocat)
        print(f"Could not save history snapshot: {e}")
    sig = _flags_signature(flags)
    last_sig = _load_last_signature()

    text = _build_notification_text(flags)
    if text and sig != last_sig:
        notify("Local Copilot — check this", text)
        _save_last_signature(sig)
    elif not text:
        # everything is clean now — reset, so it notifies again if the issue reappears
        _save_last_signature("")

    return flags


def main():
    print(f"Monitor started — checking every {CHECK_INTERVAL_SECONDS // 60} minutes. Ctrl+C to stop.")
    try:
        while True:
            run_once()
            time.sleep(CHECK_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print("\nMonitor stopped.")


if __name__ == "__main__":
    main()
