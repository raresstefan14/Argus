"""
hardware_health.py — Verificări read-only ale stării hardware-ului (Windows):
discuri (stare SMART, uzură), baterie (capacitate de design vs. actuală),
temperaturi. Unele date cer drepturi de administrator; lipsa lor e raportată
clar, fără erori. Nu modifică nimic în sistem.
"""

import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET

import psutil

from security_audit import _windows_only, _run_powershell_json

BATTERY_XML_NS = {"b": "http://schemas.microsoft.com/battery/2012"}


@_windows_only
def check_disk_health() -> dict:
    """Starea fiecărui disc fizic (Get-PhysicalDisk) plus, dacă se poate citi,
    uzura, temperatura și erorile de citire (Get-StorageReliabilityCounter, cere admin)."""
    try:
        disks = _run_powershell_json(
            "ConvertTo-Json -InputObject @(Get-PhysicalDisk | Select-Object DeviceId, FriendlyName, "
            "MediaType, BusType, HealthStatus, OperationalStatus, Size)"
        )
    except Exception as e:
        return {"supported": False, "reason": f"Could not read disks: {str(e)[:200]}"}

    counters_note = None
    try:
        counters = _run_powershell_json(
            "ConvertTo-Json -InputObject @(Get-PhysicalDisk | Get-StorageReliabilityCounter "
            "-ErrorAction Stop | Select-Object DeviceId, Wear, Temperature, ReadErrorsTotal)"
        )
        counters_by_id = {str(c.get("DeviceId")): c for c in counters}
    except Exception:
        counters_by_id = {}
        counters_note = (
            "Wear, temperature and read errors are unavailable (they usually need "
            "administrator rights: run Argus as administrator to see them)."
        )

    results = []
    for d in disks:
        counter = counters_by_id.get(str(d.get("DeviceId")), {})
        results.append({
            "name": d.get("FriendlyName"),
            "media_type": d.get("MediaType"),
            "bus_type": d.get("BusType"),
            "size_gb": round(d["Size"] / (1024 ** 3), 1) if d.get("Size") else None,
            "health_status": d.get("HealthStatus"),
            "operational_status": d.get("OperationalStatus"),
            "wear_percent": counter.get("Wear"),           # 0 = nou, 100 = durata de viață estimată consumată
            "temperature_c": counter.get("Temperature"),
            "read_errors_total": counter.get("ReadErrorsTotal"),
        })
    return {"supported": True, "disks": results, "note": counters_note}


@_windows_only
def check_battery_health() -> dict:
    """Capacitatea de design vs. capacitatea la încărcare completă, din `powercfg /batteryreport /xml`."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        report_path = os.path.join(tmp_dir, "battery_report.xml")
        try:
            subprocess.run(
                ["powercfg", "/batteryreport", "/xml", "/output", report_path],
                capture_output=True, text=True, timeout=30,
            )
            root = ET.parse(report_path).getroot()
        except (OSError, subprocess.SubprocessError, ET.ParseError) as e:
            return {"supported": False, "reason": f"Battery report unavailable: {e}"}

    batteries = []
    for b in root.findall(".//b:Batteries/b:Battery", BATTERY_XML_NS):
        def text(tag):
            el = b.find(f"b:{tag}", BATTERY_XML_NS)
            return el.text.strip() if el is not None and el.text else None

        try:
            design = int(text("DesignCapacity"))
            full = int(text("FullChargeCapacity"))
        except (TypeError, ValueError):
            design, full = None, None
        wear = round(max(0.0, (1 - full / design) * 100), 1) if design and full is not None else None
        batteries.append({
            "name": text("Id"),
            "manufacturer": text("Manufacturer"),
            "design_capacity_mwh": design,
            "full_charge_capacity_mwh": full,
            "wear_percent": wear,
        })
    return {"supported": True, "has_battery": bool(batteries), "batteries": batteries}


def check_temperatures() -> dict:
    """Temperaturi prin psutil. Pe Windows psutil nu are senzori de temperatură,
    deci de obicei răspunsul e "unavailable"."""
    read_sensors = getattr(psutil, "sensors_temperatures", None)
    if read_sensors is None:
        return {"supported": False, "reason": "unavailable: temperature sensors are not exposed on this system"}
    try:
        sensors = read_sensors()
    except Exception as e:
        return {"supported": False, "reason": f"unavailable: {e}"}
    if not sensors:
        return {"supported": False, "reason": "unavailable: no temperature sensors found"}
    return {
        "supported": True,
        "sensors": {
            name: [
                {"label": s.label or name, "current_c": s.current, "high_c": s.high, "critical_c": s.critical}
                for s in entries
            ]
            for name, entries in sensors.items()
        },
    }
