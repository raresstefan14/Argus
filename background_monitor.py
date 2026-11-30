"""
background_monitor.py — Runs silently in the background (no window) and notifies
you via a Windows toast notification only when something is actually worth
noticing (high CPU, high RAM, new external connections). Does not open any
chat window — it's a quiet watchdog.

Recommended: run with pythonw.exe (no console window), either manually or as
a scheduled task at logon (see install_background_task.bat).

Optional: `--tray` shows the mascot in the system tray (idle / warning / alert,
thinking during a check), with a menu to open Argus, check now, pause
notifications for 1 hour, or quit.
"""

import time
import json
import os
import sys
import hashlib
import subprocess
import threading

from collector import build_report
from analyzer import build_flags, mood_from_flags
from history import save_snapshot
from settings import load_settings

try:
    from plyer import notification
    NOTIFICATIONS_AVAILABLE = True
except ImportError:
    NOTIFICATIONS_AVAILABLE = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE_DIR, "monitor_state.json")
MOOD_IMAGES = {
    "ok": "mascot-idle.png",
    "warning": "mascot-warning.png",
    "alert": "mascot-alert.png",
    "thinking": "mascot-thinking.png",
}
PAUSE_SECONDS = 60 * 60

_notifications_paused_until = 0.0


def notifications_paused() -> bool:
    return time.time() < _notifications_paused_until


def check_interval_seconds() -> int:
    """Intervalul din Settings (implicit 15 minute), citit la fiecare rulare."""
    return load_settings()["monitor_interval_minutes"] * 60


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
    # în pauză (sau cu notificările oprite din Settings) nu salvăm semnătura, ca problema să fie anunțată după pauză dacă e tot acolo
    if text and sig != last_sig and not notifications_paused() and load_settings()["notifications"]:
        notify("Local Copilot — check this", text)
        _save_last_signature(sig)
    elif not text:
        # everything is clean now — reset, so it notifies again if the issue reappears
        _save_last_signature("")

    return flags


def main():
    print(f"Monitor started — checking every {check_interval_seconds() // 60} minutes. Ctrl+C to stop.")
    try:
        while True:
            run_once()
            time.sleep(check_interval_seconds())
    except KeyboardInterrupt:
        print("\nMonitor stopped.")


def _tray_image(file_name: str):
    """Mascota încadrată într-un pătrat transparent de 64x64 (imaginile nu sunt pătrate)."""
    from PIL import Image
    image = Image.open(os.path.join(BASE_DIR, "assets", file_name)).convert("RGBA")
    image.thumbnail((64, 64), Image.LANCZOS)
    square = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    square.paste(image, ((64 - image.width) // 2, (64 - image.height) // 2), image)
    return square


def run_tray():
    """Monitorul cu icon în system tray. pystray rulează în firul principal,
    verificările într-un fir separat."""
    import pystray

    images = {mood: _tray_image(name) for mood, name in MOOD_IMAGES.items()}
    check_now = threading.Event()
    stopping = threading.Event()
    desktop_app = {"process": None}

    def show(icon, mood, title):
        icon.icon = images[mood]
        icon.title = title[:127]  # Windows taie tooltip-ul la 128 de caractere

    def monitor_loop(icon):
        icon.visible = True
        while not stopping.is_set():
            show(icon, "thinking", "Argus: checking...")
            try:
                flags = run_once()
                show(icon, mood_from_flags(flags), "Argus: " + (_build_notification_text(flags) or "all good"))
            except Exception as e:
                show(icon, "warning", f"Argus: check failed ({e})")
            check_now.wait(check_interval_seconds())
            check_now.clear()

    def open_argus(icon, item):
        # nu pornim o a doua fereastră dacă prima e încă deschisă
        if desktop_app["process"] is None or desktop_app["process"].poll() is not None:
            desktop_app["process"] = subprocess.Popen(
                [sys.executable, os.path.join(BASE_DIR, "desktop_app.py")], cwd=BASE_DIR)

    def toggle_pause(icon, item):
        global _notifications_paused_until
        _notifications_paused_until = 0.0 if notifications_paused() else time.time() + PAUSE_SECONDS

    def quit_tray(icon, item):
        stopping.set()
        check_now.set()
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("Deschide Argus", open_argus, default=True),
        pystray.MenuItem("Verifică acum", lambda icon, item: check_now.set()),
        pystray.MenuItem("Pauză notificări 1h", toggle_pause, checked=lambda item: notifications_paused()),
        pystray.MenuItem("Ieșire", quit_tray),
    )
    pystray.Icon("argus", images["ok"], "Argus", menu).run(setup=monitor_loop)


if __name__ == "__main__":
    if "--tray" in sys.argv:
        run_tray()
    else:
        main()
