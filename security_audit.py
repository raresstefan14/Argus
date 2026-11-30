"""
security_audit.py — Verificări suplimentare de securitate/mentenanță,
folosind doar unelte native Windows (winget, registry, netsh, PowerShell).
Fiecare funcție e independentă și poate fi apelată separat (unele
durează câteva secunde, deci nu le rulăm automat la fiecare mesaj).
"""

import json
import os
import platform
import subprocess
import re


def _windows_only(func):
    def wrapper(*args, **kwargs):
        if platform.system() != "Windows":
            return {"supported": False, "reason": "Windows only"}
        return func(*args, **kwargs)
    return wrapper


@_windows_only
def check_outdated_software(timeout: int = 30) -> dict:
    """Listează aplicațiile cu update disponibil, via winget."""
    try:
        result = subprocess.run(
            ["winget", "upgrade", "--accept-source-agreements"],
            capture_output=True, text=True, timeout=timeout,
        )
    except FileNotFoundError:
        return {"supported": False, "reason": "winget nu e instalat"}
    except subprocess.TimeoutExpired:
        return {"supported": False, "reason": "winget a durat prea mult"}

    lines = [l for l in result.stdout.splitlines() if l.strip()]
    outdated = []
    started = False
    for line in lines:
        if line.strip().startswith("---") or line.strip().startswith("Name"):
            started = True
            continue
        if not started:
            continue
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) >= 4:
            outdated.append({
                "name": parts[0],
                "current_version": parts[2] if len(parts) > 2 else None,
                "available_version": parts[3] if len(parts) > 3 else None,
            })

    return {"supported": True, "outdated_count": len(outdated), "outdated_software": outdated[:20]}


@_windows_only
def check_wifi_security() -> dict:
    """Verifică tipul de autentificare al Wi-Fi-ului curent conectat."""
    try:
        result = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"],
            capture_output=True, text=True, timeout=10,
        )
    except Exception as e:
        return {"supported": False, "reason": str(e)}

    ssid, auth = None, None
    for raw_line in result.stdout.splitlines():
        line = raw_line.strip()
        if line.lower().startswith("ssid") and "bssid" not in line.lower() and ":" in line:
            ssid = line.split(":", 1)[1].strip()
        if line.lower().startswith("authentication") and ":" in line:
            auth = line.split(":", 1)[1].strip()

    weak = auth in ("Open", "WEP", "WPA-Personal") if auth else None
    return {"supported": True, "ssid": ssid, "authentication": auth, "weak_security": weak}


@_windows_only
def check_camera_mic_access() -> dict:
    """Listează aplicațiile cu permisiune de cameră/microfon (Windows privacy store)."""
    import winreg

    paths = {
        "camera_apps": r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam",
        "microphone_apps": r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone",
    }
    results = {"supported": True, "camera_apps": [], "microphone_apps": []}

    for key_name, path in paths.items():
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except FileNotFoundError:
            continue
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(key, i)
                i += 1
            except OSError:
                break
            if sub.lower() == "nonpackaged":
                continue
            try:
                subkey = winreg.OpenKey(key, sub)
                value, _ = winreg.QueryValueEx(subkey, "Value")
                if value == "Allow":
                    results[key_name].append(sub)
            except FileNotFoundError:
                continue

    return results


@_windows_only
def check_startup_programs() -> dict:
    """Listează programele care pornesc automat cu Windows (registry Run keys)."""
    import winreg

    run_keys = [
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
    ]
    startup_items = []
    for hive, path in run_keys:
        try:
            key = winreg.OpenKey(hive, path)
        except FileNotFoundError:
            continue
        i = 0
        while True:
            try:
                name, value, _ = winreg.EnumValue(key, i)
                startup_items.append({"name": name, "command": value})
                i += 1
            except OSError:
                break

    return {"supported": True, "startup_items": startup_items}


def find_large_files(base_dirs=None, top_n=10, min_size_mb=100):
    """Găsește cele mai mari fișiere din Downloads/Desktop (implicit) — util
    ca sfat de eliberare de spațiu pe disc. Funcționează pe orice OS."""
    if base_dirs is None:
        home = os.path.expanduser("~")
        base_dirs = [os.path.join(home, "Downloads"), os.path.join(home, "Desktop")]

    large_files = []
    for base in base_dirs:
        if not os.path.isdir(base):
            continue
        for root, _dirs, files in os.walk(base):
            for f in files:
                path = os.path.join(root, f)
                try:
                    size = os.path.getsize(path)
                    if size >= min_size_mb * 1024 * 1024:
                        large_files.append({"path": path, "size_mb": round(size / (1024 * 1024), 1)})
                except OSError:
                    continue

    large_files.sort(key=lambda x: x["size_mb"], reverse=True)
    return {"supported": True, "large_files": large_files[:top_n]}


def _run_powershell_json(command: str, timeout: int = 20):
    """Rulează o comandă PowerShell read-only și returnează output-ul ei JSON parsat."""
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, text=True, timeout=timeout,
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(result.stderr.strip() or "no output")
    return json.loads(result.stdout)


@_windows_only
def check_defender_firewall() -> dict:
    """Verifică dacă Windows Defender (antivirus, protecție în timp real) și
    Windows Firewall (fiecare profil: Domain, Private, Public) sunt pornite."""
    defender = {}
    try:
        status = _run_powershell_json(
            "Get-MpComputerStatus | Select-Object AMServiceEnabled, AntivirusEnabled, "
            "RealTimeProtectionEnabled, AntivirusSignatureAge | ConvertTo-Json"
        )
        defender = {
            "service_enabled": status.get("AMServiceEnabled"),
            "antivirus_enabled": status.get("AntivirusEnabled"),
            "real_time_protection": status.get("RealTimeProtectionEnabled"),
            "signature_age_days": status.get("AntivirusSignatureAge"),
        }
    except Exception as e:
        # ex: alt antivirus a dezactivat Defender, sau cmdlet-ul lipsește
        defender = {"available": False, "reason": str(e)[:200]}

    firewall = {}
    try:
        # @(...) ca să primim mereu o listă, chiar și cu un singur profil
        profiles = _run_powershell_json(
            "ConvertTo-Json -InputObject @(Get-NetFirewallProfile | Select-Object Name, Enabled)"
        )
        # Enabled e GpoBoolean: 1 = pornit, 0 = oprit, 2 = neconfigurat
        firewall = {p["Name"]: p["Enabled"] in (1, True) for p in profiles}
    except Exception as e:
        firewall = {"available": False, "reason": str(e)[:200]}

    issues = []
    if defender.get("real_time_protection") is False or defender.get("antivirus_enabled") is False:
        issues.append("Windows Defender protection is turned off")
    off_profiles = [] if "available" in firewall else [name for name, enabled in firewall.items() if not enabled]
    if off_profiles:
        issues.append("Firewall is off for: " + ", ".join(off_profiles))

    return {"supported": True, "defender": defender, "firewall": firewall, "issues": issues}
