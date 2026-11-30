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
import shutil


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

    executables = [_startup_executable(item["command"]) for item in startup_items]
    existing = sorted({path for path in executables if path and os.path.isfile(path)})
    signatures, signature_note = _signatures(existing)
    boot_delays, boot_note = _boot_delays_by_file()

    for item, path in zip(startup_items, executables):
        # lexists: și alias-urile din WindowsApps (reparse points) contează ca existente
        exists = os.path.lexists(path) if path else None
        sig = signatures.get(path, {})
        item.update({
            "executable": path,
            "exists": exists,
            "orphan": exists is False,  # intrarea pornește un fișier care nu mai e pe disc
            "signature": sig.get("status"),
            "publisher": sig.get("publisher"),
            "publisher_verified": sig.get("status") == "valid",
            "suspicious_location": _suspicious_location(path),
            "boot_impact": _boot_impact(path, exists, boot_delays),
        })

    return {
        "supported": True,
        "startup_items": startup_items,
        "notes": [n for n in (
            signature_note,
            boot_note,
            "Many legitimate apps (Discord, Spotify, OneDrive...) install per user in AppData; "
            "a startup entry there matters mostly when it is also unsigned or from an unknown publisher.",
        ) if n],
    }


EXECUTABLE_PATTERN = re.compile(r"^(.+?\.(?:exe|com|bat|cmd|scr))(?=\s|$)", re.IGNORECASE)


def _startup_executable(command: str):
    """Calea executabilului dintr-o comandă Run: "C:\\x y\\a.exe" -arg, C:\\x y\\a.exe -arg, %windir%\\a.exe, a.exe."""
    command = os.path.expandvars((command or "").strip())
    if command.startswith('"'):
        end = command.find('"', 1)
        path = command[1:end] if end > 0 else command[1:]
    else:
        match = EXECUTABLE_PATTERN.match(command)
        path = match.group(1) if match else command.split(" ", 1)[0]
    if path and not os.path.isabs(path):
        path = shutil.which(path) or path  # ex: "rundll32.exe ..." -> C:\\Windows\\System32\\rundll32.exe
    return os.path.normpath(path) if path else None


def _suspicious_location(path):
    """'Temp' sau 'AppData' dacă executabilul e într-o locație des folosită de malware, altfel None."""
    if not path:
        return None
    lowered = os.path.normcase(os.path.abspath(path))
    locations = [
        ("Temp", os.environ.get("TEMP")), ("Temp", os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Temp")),
        ("AppData", os.environ.get("APPDATA")), ("AppData", os.environ.get("LOCALAPPDATA")),
    ]
    for label, root in locations:  # Temp e verificat primul: %TEMP% e de obicei în AppData\Local
        if root and lowered.startswith(os.path.normcase(os.path.abspath(root)) + os.sep):
            return label
    return None


def _signatures(paths: list):
    """Semnătura Authenticode + editorul pentru fiecare fișier, într-un singur apel PowerShell."""
    if not paths:
        return {}, None
    command = (
        "$paths = $env:ARGUS_PATHS | ConvertFrom-Json; "
        "ConvertTo-Json -Compress -InputObject @($paths | ForEach-Object { "
        "$s = Get-AuthenticodeSignature -LiteralPath $_; "
        "[pscustomobject]@{ Path = $_; Status = [string]$s.Status; "
        "Signer = if ($s.SignerCertificate) { $s.SignerCertificate.GetNameInfo('SimpleName', $false) } else { $null }; "
        "Company = (Get-Item -LiteralPath $_).VersionInfo.CompanyName } })"
    )
    try:
        rows = _run_powershell_json(command, timeout=60, extra_env={"ARGUS_PATHS": json.dumps(paths)})
    except Exception as e:
        return {}, f"Digital signatures could not be checked: {str(e)[:150]}"
    statuses = {"Valid": "valid", "NotSigned": "not_signed"}
    result = {}
    for row in rows:
        signer = row.get("Signer") if isinstance(row.get("Signer"), str) else None
        company = row.get("Company") if isinstance(row.get("Company"), str) else None
        status = statuses.get(row.get("Status"), f"invalid ({row.get('Status')})")
        # editorul verificat vine din certificat; altfel doar ce scrie în fișier (nu e garantat)
        result[os.path.normpath(row["Path"])] = {"status": status, "publisher": signer if status == "valid" else company}
    return result, None


def _boot_delays_by_file():
    """Întârzierea maximă la boot (ms) per fișier, din evenimentele 101-110 Diagnostics-Performance."""
    command = (
        "ConvertTo-Json -Compress -InputObject @(Get-WinEvent -FilterHashtable "
        "@{LogName='Microsoft-Windows-Diagnostics-Performance/Operational'; Id=101..110} "
        "-MaxEvents 500 -ErrorAction SilentlyContinue | ForEach-Object { $d = @{}; "
        "([xml]$_.ToXml()).Event.EventData.Data | ForEach-Object { $d[$_.Name] = $_.'#text' }; "
        "[pscustomobject]@{ Name = $d['Name']; FileName = $d['FileName']; Degradation = $d['DegradationTime'] } })"
    )
    try:
        rows = _run_powershell_json(command, timeout=60)
    except Exception as e:
        return {}, f"Boot performance events could not be read: {str(e)[:150]}"
    delays = {}
    for row in rows:
        for key in ("FileName", "Name"):
            name = row.get(key)
            if isinstance(name, str) and name.strip():
                try:
                    ms = int(row.get("Degradation"))
                except (TypeError, ValueError):
                    continue
                file_name = os.path.basename(name.strip()).lower()
                delays[file_name] = max(delays.get(file_name, 0), ms)
                break
    if not delays:
        return {}, "No boot slowdown events recorded by Windows; boot impact is estimated from executable size."
    return delays, None


def _boot_impact(path, exists, boot_delays: dict):
    """Impactul la pornire: din evenimentele Windows dacă există, altfel euristică după dimensiune."""
    if not path or not exists:
        return None
    delay = boot_delays.get(os.path.basename(path).lower())
    if delay is not None:
        level = "high" if delay >= 1000 else "medium" if delay >= 300 else "low"
        return {"level": level, "source": "windows_boot_events", "boot_delay_ms": delay}
    # shortcut: dimensiunea .exe e un semnal slab (un launcher mic poate porni o aplicație mare)
    try:
        size_mb = round(os.path.getsize(path) / (1024 * 1024), 1)
    except OSError:
        return None  # ex: alias WindowsApps, fără dimensiune reală
    level = "high" if size_mb >= 50 else "medium" if size_mb >= 5 else "low"
    return {"level": level, "source": "executable_size_estimate", "executable_size_mb": size_mb}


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


def _run_powershell_json(command: str, timeout: int = 20, extra_env: dict = None):
    """Rulează o comandă PowerShell read-only și returnează output-ul ei JSON parsat.
    Date externe (ex: căi din registry) se dau prin extra_env, NICIODATĂ lipite în comandă."""
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, text=True, timeout=timeout,
        env={**os.environ, **extra_env} if extra_env else None,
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


# Evenimente importante, cu o explicație simplă pentru utilizatori netehnici
EVENT_CATEGORIES = {
    "bsod": "Blue screen crash: Windows hit a serious error and had to restart.",
    "unexpected_shutdown": "The PC turned off or restarted without shutting down properly "
                           "(power loss, a freeze, or holding the power button).",
    "app_crash": "An application crashed and closed unexpectedly.",
    "disk_error": "The storage drive reported a problem reading or writing data.",
}
DISK_EVENT_SOURCES = {
    "disk", "ntfs", "microsoft-windows-ntfs", "stornvme", "storahci", "nvme", "volmgr",
    "partmgr", "iastora", "iastorac", "iastoravc", "microsoft-windows-storport",
}


def _event_category(source: str, event_id: int):
    source = (source or "").lower()
    if source == "microsoft-windows-wer-systemerrorreporting" and event_id == 1001:
        return "bsod"
    if source == "microsoft-windows-kernel-power" and event_id == 41:
        return "unexpected_shutdown"
    if source == "application error" and event_id == 1000:
        return "app_crash"
    if source in DISK_EVENT_SOURCES:
        return "disk_error"
    return None


@_windows_only
def check_recent_critical_events(days: int = 7, max_events: int = 50) -> dict:
    """Evenimentele Critical și Error din jurnalele System și Application din ultimele `days` zile
    (cel mult `max_events` per jurnal, cele mai recente), grupate după sursă și ID."""
    days, max_events = int(days), int(max_events)  # int() ca nimic altceva să nu ajungă în comanda PowerShell
    command = (
        f"$start = (Get-Date).AddDays(-{days}); $events = @(); "
        "foreach ($log in 'System', 'Application') { "
        f"$events += @(Get-WinEvent -FilterHashtable @{{LogName=$log; Level=1,2; StartTime=$start}} "
        f"-MaxEvents {max_events} -ErrorAction SilentlyContinue | Select-Object "
        "@{n='Log';e={$_.LogName}}, @{n='Time';e={$_.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss')}}, "
        "ProviderName, Id, Level, "
        "@{n='App';e={ if ($_.ProviderName -eq 'Application Error' -and $_.Id -eq 1000) "
        "{ [string]$_.Properties[0].Value } else { $null } }}, "
        "@{n='Message';e={ if ($_.Message) { $_.Message.Substring(0, [Math]::Min(200, $_.Message.Length)) } "
        "else { $null } }}) }; "
        "ConvertTo-Json -InputObject $events -Compress"
    )
    try:
        events = _run_powershell_json(command, timeout=60)
    except Exception as e:
        return {"supported": False, "reason": f"Could not read the event logs: {str(e)[:200]}"}

    groups = {}
    for ev in events:
        source, event_id = ev.get("ProviderName"), ev.get("Id")
        app = ev.get("App") if isinstance(ev.get("App"), str) else None  # PS 5.1 serializează null ca {}
        key = (source, event_id, app)
        group = groups.get(key)
        if group is None:
            category = _event_category(source, event_id)
            group = groups[key] = {
                "source": source,
                "event_id": event_id,
                "log": ev.get("Log"),
                "level": "critical" if ev.get("Level") == 1 else "error",
                "category": category,
                "plain_explanation": EVENT_CATEGORIES.get(category),
                "count": 0,
                "last_seen": ev.get("Time"),
                "latest_message": ev.get("Message") if isinstance(ev.get("Message"), str) else None,
            }
            if app:
                group["app"] = app
        group["count"] += 1
        if (ev.get("Time") or "") > (group["last_seen"] or ""):
            group["last_seen"] = ev.get("Time")
            if isinstance(ev.get("Message"), str):
                group["latest_message"] = ev["Message"]

    # cele marcate primele, apoi cele mai frecvente
    ordered = sorted(groups.values(), key=lambda g: (g["category"] is None, -g["count"]))
    highlights = {cat: sum(g["count"] for g in ordered if g["category"] == cat) for cat in EVENT_CATEGORIES}
    return {
        "supported": True,
        "days": days,
        "events_read": len(events),
        "limit_note": f"Only the {max_events} most recent Critical/Error events per log (System, Application) are read.",
        "highlights": highlights,
        "groups": ordered,
    }
