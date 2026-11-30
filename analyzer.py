"""
analyzer.py - Applies simple, deterministic rules over the raw report BEFORE
sending it to the LLM. Goal: the model explains observations already
identified precisely by code, instead of "guessing" what's relevant from
a huge JSON blob - this drastically reduces vague or hallucinated answers,
especially with small models.
"""

from history import process_baselines

CPU_THRESHOLD = 15.0        # normalized %, per process
MEMORY_THRESHOLD = 85.0     # % of total RAM used, system-wide
DISK_THRESHOLD = 90.0       # % of disk used

# Baseline (history.py): an extra signal next to the fixed thresholds above, not a replacement
ANOMALY_STDEVS = 3          # flag CPU above usual mean + 3 standard deviations...
ANOMALY_MIN_CPU = 10.0      # ...and above 10% absolute (ignores tiny jumps of idle processes)
BASELINE_MIN_DAYS = 3       # less history than this -> no anomaly detection


def flag_high_cpu_processes(report, threshold=CPU_THRESHOLD):
    return [
        p for p in report.get("top_processes", [])
        if (p.get("cpu_percent") or 0) >= threshold
    ]


def flag_external_connections(report):
    """Connections to addresses that are NOT loopback (127.0.0.1 / ::1) -
    those are the ones actually worth mentioning; the rest is normal
    internal traffic."""
    external = []
    for c in report.get("network_connections", []):
        remote = c.get("remote") or ""
        # fără adresă = intrarea {"error": ...} pusă de collector când nu are drepturi de admin
        if remote and not remote.startswith("127.0.0.1") and not remote.startswith("::1"):
            external.append(c)
    return external


def flag_anomalous_processes(report):
    """Processes using much more CPU than they usually do on this PC (last 7 days).
    Returns (anomalies, status note for the model)."""
    try:
        history = process_baselines(days=7)
    except Exception as e:
        return [], f"Anomaly detection unavailable (history could not be read: {e})."
    if history["days_of_data"] < BASELINE_MIN_DAYS:
        return [], (
            f"Anomaly detection is off: only {history['days_of_data']} days of history, "
            f"needs at least {BASELINE_MIN_DAYS} (background_monitor.py collects it)."
        )

    anomalies = []
    for p in report.get("top_processes", []):
        baseline = history["baselines"].get(p.get("name"))
        cpu = p.get("cpu_percent") or 0
        if baseline is None or cpu < ANOMALY_MIN_CPU:
            continue
        if cpu > baseline["mean"] + ANOMALY_STDEVS * baseline["stdev"]:
            anomalies.append({
                "name": p.get("name"),
                "pid": p.get("pid"),
                "cpu_percent": cpu,
                "usual_cpu_percent": baseline["mean"],
                "usual_cpu_stdev": baseline["stdev"],
            })
    return anomalies, f"Compared against {history['days_of_data']} days of this PC's history."


def build_flags(report):
    """Returns a structured summary, ready to send to the LLM."""
    high_cpu = flag_high_cpu_processes(report)
    external_conns = flag_external_connections(report)
    anomalous, anomaly_note = flag_anomalous_processes(report)
    mem_percent = report.get("memory", {}).get("used_percent", 0)
    disk = report.get("disk", {})
    disk_percent = disk.get("used_percent", 0)
    system = report.get("system", {})
    memory = report.get("memory", {})

    return {
        "memory_warning": mem_percent >= MEMORY_THRESHOLD,
        "memory_used_percent": mem_percent,
        "disk_warning": disk_percent >= DISK_THRESHOLD,
        "disk_used_percent": disk_percent,
        "disk_free_gb": disk.get("free_gb"),
        "disk_total_gb": disk.get("total_gb"),
        "hardware_specs": {
            "operating_system": system.get("os"),
            "os_version": system.get("os_version"),
            "architecture": system.get("architecture"),
            "processor_model": system.get("processor_model"),
            "logical_cpu_cores": system.get("cpu_cores_logical"),
            "physical_cpu_cores": system.get("cpu_cores_physical"),
            "graphics_adapters": system.get("graphics_adapters", []),
            "installed_memory_gb": memory.get("total_gb"),
            "system_drive_total_gb": disk.get("total_gb"),
            "system_drive_free_gb": disk.get("free_gb"),
        },
        "high_cpu_processes": [
            {"name": p.get("name"), "pid": p.get("pid"), "cpu_percent": p.get("cpu_percent")}
            for p in high_cpu
        ],
        "external_connections": [
            {"process": c.get("process"), "pid": c.get("pid"), "remote": c.get("remote")}
            for c in external_conns
        ],
        "anomalous_processes": anomalous,
        "anomaly_detection": anomaly_note,
        "nothing_flagged": (
            mem_percent < MEMORY_THRESHOLD
            and disk_percent < DISK_THRESHOLD
            and not high_cpu
            and not external_conns
            and not anomalous
        ),
    }


def mood_from_flags(flags):
    """Starea mascotei (în app și în tray): "ok", "warning" sau "alert"."""
    if flags.get("nothing_flagged"):
        return "ok"
    if flags.get("high_cpu_processes") or flags.get("memory_warning") or flags.get("disk_warning"):
        return "alert"
    if flags.get("external_connections"):
        return "warning"
    return "ok"
