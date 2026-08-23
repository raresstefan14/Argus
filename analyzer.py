"""
analyzer.py - Applies simple, deterministic rules over the raw report BEFORE
sending it to the LLM. Goal: the model explains observations already
identified precisely by code, instead of "guessing" what's relevant from
a huge JSON blob - this drastically reduces vague or hallucinated answers,
especially with small models.
"""

CPU_THRESHOLD = 15.0        # normalized %, per process
MEMORY_THRESHOLD = 85.0     # % of total RAM used, system-wide
DISK_THRESHOLD = 90.0       # % of disk used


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
        if not remote.startswith("127.0.0.1") and not remote.startswith("::1"):
            external.append(c)
    return external


def build_flags(report):
    """Returns a structured summary, ready to send to the LLM."""
    high_cpu = flag_high_cpu_processes(report)
    external_conns = flag_external_connections(report)
    mem_percent = report.get("memory", {}).get("used_percent", 0)
    disk_percent = report.get("disk", {}).get("used_percent", 0)

    return {
        "memory_warning": mem_percent >= MEMORY_THRESHOLD,
        "memory_used_percent": mem_percent,
        "disk_warning": disk_percent >= DISK_THRESHOLD,
        "disk_used_percent": disk_percent,
        "high_cpu_processes": [
            {"name": p.get("name"), "pid": p.get("pid"), "cpu_percent": p.get("cpu_percent")}
            for p in high_cpu
        ],
        "external_connections": [
            {"process": c.get("process"), "pid": c.get("pid"), "remote": c.get("remote")}
            for c in external_conns
        ],
        "nothing_flagged": (
            mem_percent < MEMORY_THRESHOLD
            and disk_percent < DISK_THRESHOLD
            and not high_cpu
            and not external_conns
        ),
    }
