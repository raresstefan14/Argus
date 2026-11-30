"""
history.py — Istoric local de metrici (SQLite, doar standard library).
background_monitor.py salvează un snapshot la fiecare rulare; datele mai vechi
decât retenția din Settings (implicit 30 de zile) se șterg automat. Totul rămâne în history.db, pe acest calculator.
"""

import json
import os
import sqlite3
import statistics
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta

from settings import load_settings

DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "history.db")
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"  # ora locală; ca text se sortează corect cronologic


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE IF NOT EXISTS snapshots ("
        " timestamp TEXT NOT NULL,"
        " cpu_total REAL,"
        " ram_percent REAL,"
        " disk_percent REAL,"
        " top_processes TEXT,"
        " suspicious_connections INTEGER)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_snapshots_timestamp ON snapshots (timestamp)")
    return conn


def _to_timestamp(value) -> str:
    """Acceptă datetime sau text ISO ('2026-11-29 20:00', '2026-11-29T20:00:00', '2026-11-29')."""
    if not isinstance(value, datetime):
        value = datetime.fromisoformat(str(value).strip())  # ValueError dacă formatul e greșit
    return value.strftime(TIME_FORMAT)


def save_snapshot(report: dict, flags: dict) -> None:
    """Salvează un snapshot din raportul collector + flag-urile analyzer, apoi șterge datele vechi."""
    top5 = [
        {"name": p.get("name"), "cpu_percent": p.get("cpu_percent")}
        for p in report.get("top_processes", [])[:5]
    ]
    # intrarea {"error": ...} (acces refuzat) nu e o conexiune
    suspicious = sum(1 for c in flags.get("external_connections", []) if c.get("remote"))
    now = datetime.now()
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?)",
            (
                now.strftime(TIME_FORMAT),
                report.get("cpu", {}).get("percent_total"),
                flags.get("memory_used_percent"),
                flags.get("disk_used_percent"),
                json.dumps(top5, ensure_ascii=False),
                suspicious,
            ),
        )
        conn.execute(
            "DELETE FROM snapshots WHERE timestamp < ?",
            ((now - timedelta(days=load_settings()["history_retention_days"])).strftime(TIME_FORMAT),),
        )


def get_range(start, end) -> list:
    """Toate snapshot-urile dintre start și end (inclusiv), în ordine cronologică."""
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT * FROM snapshots WHERE timestamp BETWEEN ? AND ? ORDER BY timestamp",
            (_to_timestamp(start), _to_timestamp(end)),
        ).fetchall()
    snapshots = []
    for row in rows:
        snapshot = dict(row)
        snapshot["top_processes"] = json.loads(snapshot["top_processes"] or "[]")
        snapshots.append(snapshot)
    return snapshots


def _stats(snapshots: list, field: str) -> dict:
    values = [(s[field], s["timestamp"]) for s in snapshots if s[field] is not None]
    if not values:
        return {"average": None, "peak": None, "peak_at": None}
    peak, peak_at = max(values)
    return {"average": round(sum(v for v, _ in values) / len(values), 1), "peak": peak, "peak_at": peak_at}


def summary_for_period(start, end) -> dict:
    """Medii, vârfuri (cu ora lor) și procesele care apar cel mai des în top 5 CPU."""
    snapshots = get_range(start, end)
    summary = {
        "start": _to_timestamp(start),
        "end": _to_timestamp(end),
        "snapshot_count": len(snapshots),
    }
    if not snapshots:
        summary["note"] = "No snapshots recorded in this period (is background_monitor.py running?)."
        return summary

    process_counts = Counter()
    process_peak_cpu = {}
    for s in snapshots:
        for p in s["top_processes"]:
            name = p.get("name")
            if not name:
                continue
            process_counts[name] += 1
            process_peak_cpu[name] = max(process_peak_cpu.get(name, 0), p.get("cpu_percent") or 0)

    summary.update({
        "cpu_total": _stats(snapshots, "cpu_total"),
        "ram_percent": _stats(snapshots, "ram_percent"),
        "disk_percent": _stats(snapshots, "disk_percent"),
        "suspicious_connections": _stats(snapshots, "suspicious_connections"),
        "most_frequent_top_processes": [
            {"name": name, "times_in_top5": count, "peak_cpu_percent": process_peak_cpu[name]}
            for name, count in process_counts.most_common(5)
        ],
    })
    return summary


def process_baselines(days: int = 7, min_samples: int = 20) -> dict:
    """CPU-ul obișnuit (medie + deviație standard) al proceselor care apar des în top 5,
    din ultimele `days` zile. Un proces intră doar cu cel puțin `min_samples` apariții.
    days_of_data = intervalul dintre primul și ultimul snapshot din fereastră."""
    end = datetime.now()
    snapshots = get_range(end - timedelta(days=days), end)
    if not snapshots:
        return {"days_of_data": 0.0, "baselines": {}}
    first = datetime.strptime(snapshots[0]["timestamp"], TIME_FORMAT)
    last = datetime.strptime(snapshots[-1]["timestamp"], TIME_FORMAT)

    samples = {}
    for s in snapshots:
        for p in s["top_processes"]:
            if p.get("name") and p.get("cpu_percent") is not None:
                samples.setdefault(p["name"], []).append(p["cpu_percent"])

    # shortcut: CPU-ul e salvat doar când procesul e în top 5, deci media e cea „din momentele active”
    # (mai mare decât media reală) — detectarea iese mai prudentă; dacă vrei media reală, salvează mai multe procese
    baselines = {
        name: {"mean": round(statistics.mean(values), 2), "stdev": round(statistics.stdev(values), 2),
               "samples": len(values)}
        for name, values in samples.items() if len(values) >= min_samples
    }
    return {"days_of_data": round((last - first).total_seconds() / 86400, 1), "baselines": baselines}
