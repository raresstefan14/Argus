"""
collector.py — Adună un raport de diagnostic despre sistemul local.
Nu trimite nimic pe internet — totul rămâne local.
"""

import os
import json
import platform
import socket
import subprocess
import time
from functools import lru_cache
import psutil


def get_top_processes(n=10):
    """Returnează top N procese după utilizare CPU (normalizat 0-100%)."""
    procs = []
    core_count = psutil.cpu_count(logical=True) or 1

    # cpu_percent are nevoie de un apel "warm-up" pentru citiri corecte
    for p in psutil.process_iter(['pid', 'name']):
        try:
            p.cpu_percent(None)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    time.sleep(0.5)  # interval scurt pentru măsurare CPU per proces

    for p in psutil.process_iter(['pid', 'name', 'username']):
        try:
            info = p.info
            # psutil raportează CPU relativ la 1 nucleu (poate trece de 100% pe
            # sisteme multi-core) — normalizăm împărțind la numărul de nuclee logice,
            # ca procentul să reflecte utilizarea reală a sistemului (0-100%).
            raw_cpu = p.cpu_percent(None)
            info['cpu_percent'] = round(raw_cpu / core_count, 2)
            info['memory_percent'] = round(p.memory_percent(), 2)

            # "System Idle Process" (Windows) și "idle"/"kernel_task" (Linux/Mac)
            # nu reprezintă consum real — sunt zgomot, nu semnal util pentru diagnostic.
            if info.get('name', '').lower() in ('system idle process', 'idle', 'kernel_task'):
                continue

            procs.append(info)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    procs.sort(key=lambda x: x.get('cpu_percent') or 0, reverse=True)
    return procs[:n]


def get_network_connections():
    """Returnează conexiunile de rețea active, cu procesul asociat."""
    conns = []
    try:
        for c in psutil.net_connections(kind='inet'):
            if c.status == 'ESTABLISHED' and c.raddr:
                try:
                    proc_name = psutil.Process(c.pid).name() if c.pid else "necunoscut"
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    proc_name = "necunoscut"
                conns.append({
                    "pid": c.pid,
                    "process": proc_name,
                    "local": f"{c.laddr.ip}:{c.laddr.port}" if c.laddr else None,
                    "remote": f"{c.raddr.ip}:{c.raddr.port}" if c.raddr else None,
                })
    except (psutil.AccessDenied, PermissionError):
        # Pe unele sisteme (mai ales Windows/macOS) necesită drepturi de admin
        conns.append({"error": "Acces refuzat — rulează cu drepturi de administrator pentru date complete de rețea."})
    return conns


def get_processor_model():
    """Return the Windows processor name from its hardware registry entry when available."""
    if platform.system() == "Windows":
        try:
            import winreg

            key_path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    return platform.processor() or None


@lru_cache(maxsize=1)
def get_graphics_adapters():
    """Return Windows graphics adapter names, or None when the query is unavailable."""
    if platform.system() != "Windows":
        return None
    command = (
        "Get-CimInstance -ClassName Win32_VideoController | "
        "Select-Object -ExpandProperty Name | ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=8,
            check=True,
        )
        names = json.loads(result.stdout)
        if names is None:
            return None
        if isinstance(names, str):
            names = [names]
        return [name.strip() for name in names if isinstance(name, str) and name.strip()]
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None


def build_report():
    """Construiește raportul complet de diagnostic, ca dict (JSON-serializable)."""
    system_drive = os.environ.get("SystemDrive")
    disk_path = os.path.join(system_drive, os.sep) if system_drive else os.path.abspath(os.sep)
    disk_usage = psutil.disk_usage(disk_path)
    report = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "system": {
            "os": platform.system(),
            "os_version": platform.version(),
            "architecture": platform.machine(),
            "hostname": socket.gethostname(),
            "processor_model": get_processor_model(),
            "graphics_adapters": get_graphics_adapters(),
            "cpu_cores_logical": psutil.cpu_count(logical=True),
            "cpu_cores_physical": psutil.cpu_count(logical=False),
        },
        "cpu": {
            "percent_total": psutil.cpu_percent(interval=1),
        },
        "memory": {
            "total_gb": round(psutil.virtual_memory().total / (1024 ** 3), 2),
            "used_percent": psutil.virtual_memory().percent,
            "available_gb": round(psutil.virtual_memory().available / (1024 ** 3), 2),
        },
        "disk": {
            "total_gb": round(disk_usage.total / (1024 ** 3), 2),
            "free_gb": round(disk_usage.free / (1024 ** 3), 2),
            "used_percent": disk_usage.percent,
        },
        "top_processes": get_top_processes(),
        "network_connections": get_network_connections(),
    }
    return report


if __name__ == "__main__":
    import json
    print(json.dumps(build_report(), indent=2, ensure_ascii=False))