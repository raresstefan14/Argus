"""
test_analyzer.py — build_flags pe rapoarte fabricate, mood_from_flags și baseline-ul (anomalii CPU).
"""

import json
from contextlib import closing
from datetime import datetime, timedelta

import analyzer
import history
from analyzer import build_flags, mood_from_flags


def make_report(mem=40.0, disk=50.0, procs=None, conns=None):
    return {
        "memory": {"used_percent": mem, "total_gb": 16},
        "disk": {"used_percent": disk, "free_gb": 100, "total_gb": 500},
        "system": {},
        "top_processes": procs or [],
        "network_connections": conns or [],
    }


def conn(remote, process="app.exe", pid=100):
    return {"pid": pid, "process": process, "local": "192.168.1.5:50000", "remote": remote}


# ---- rapoarte de bază ----

def test_normal_report_flags_nothing():
    flags = build_flags(make_report())
    assert flags["nothing_flagged"] is True
    assert not flags["memory_warning"] and not flags["disk_warning"]
    assert flags["high_cpu_processes"] == [] and flags["external_connections"] == []
    assert mood_from_flags(flags) == "ok"


def test_high_ram_is_flagged_from_threshold():
    assert build_flags(make_report(mem=analyzer.MEMORY_THRESHOLD))["memory_warning"] is True
    assert build_flags(make_report(mem=analyzer.MEMORY_THRESHOLD - 0.1))["memory_warning"] is False
    flags = build_flags(make_report(mem=95))
    assert flags["nothing_flagged"] is False
    assert mood_from_flags(flags) == "alert"


def test_full_disk_is_flagged_from_threshold():
    flags = build_flags(make_report(disk=analyzer.DISK_THRESHOLD))
    assert flags["disk_warning"] is True
    assert flags["disk_used_percent"] == analyzer.DISK_THRESHOLD
    assert build_flags(make_report(disk=analyzer.DISK_THRESHOLD - 0.1))["disk_warning"] is False


def test_high_cpu_process_uses_fixed_threshold():
    procs = [{"name": "busy.exe", "pid": 1, "cpu_percent": analyzer.CPU_THRESHOLD},
             {"name": "calm.exe", "pid": 2, "cpu_percent": 3}]
    flags = build_flags(make_report(procs=procs))
    assert [p["name"] for p in flags["high_cpu_processes"]] == ["busy.exe"]


# ---- conexiuni ----

def test_loopback_connections_are_not_flagged():
    flags = build_flags(make_report(conns=[conn("127.0.0.1:8080"), conn("::1:5000")]))
    assert flags["external_connections"] == []
    assert flags["nothing_flagged"] is True


def test_internet_connection_is_flagged_with_process_and_remote():
    flags = build_flags(make_report(conns=[conn("8.8.8.8:443", process="unknown.exe", pid=4242)]))
    assert flags["external_connections"] == [{"process": "unknown.exe", "pid": 4242, "remote": "8.8.8.8:443"}]
    assert mood_from_flags(flags) == "warning"


def test_lan_connection_is_flagged_like_any_non_loopback():
    # Comportamentul actual: analyzer.py marchează ORICE adresă non-loopback, și cele din LAN.
    flags = build_flags(make_report(conns=[conn("192.168.1.20:445")]))
    assert len(flags["external_connections"]) == 1


def test_signed_browser_connection_is_flagged_like_any_non_loopback():
    # Comportamentul actual: analyzer.py nu verifică semnătura procesului, deci un browser
    # semnat care vorbește cu internetul e raportat la fel ca orice alt proces.
    flags = build_flags(make_report(conns=[conn("142.250.185.78:443", process="chrome.exe")]))
    assert flags["external_connections"][0]["process"] == "chrome.exe"


def test_access_denied_entry_is_not_an_external_connection():
    # collector.py pune {"error": ...} în listă când nu are drepturi de admin; nu e o conexiune.
    flags = build_flags(make_report(conns=[{"error": "Acces refuzat"}]))
    assert flags["external_connections"] == []


# ---- baseline / anomalii ----

def insert_snapshots(days, processes):
    """Câte un snapshot la 15 minute, pe ultimele `days` zile, cu aceleași procese."""
    now = datetime.now()
    with closing(history._connect()) as conn_db, conn_db:
        for i in range(int(days * 96)):
            ts = (now - timedelta(minutes=15 * i + 1)).strftime(history.TIME_FORMAT)
            conn_db.execute(
                "INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?)",
                (ts, 20, 50, 60, json.dumps(processes(i)), 0),
            )


def chrome_usually_8_percent(i):
    return [{"name": "chrome.exe", "cpu_percent": 6 + (i % 5)}]  # 6..10%, media 8%


def test_baseline_flags_process_far_above_its_usual_cpu():
    insert_snapshots(7, chrome_usually_8_percent)
    flags = build_flags(make_report(procs=[{"name": "chrome.exe", "pid": 7, "cpu_percent": 60}]))
    anomaly = flags["anomalous_processes"][0]
    assert anomaly["name"] == "chrome.exe" and anomaly["cpu_percent"] == 60
    assert abs(anomaly["usual_cpu_percent"] - 8) < 0.1
    assert flags["nothing_flagged"] is False


def test_baseline_ignores_normal_values_and_small_jumps():
    insert_snapshots(7, chrome_usually_8_percent)
    normal = build_flags(make_report(procs=[{"name": "chrome.exe", "pid": 7, "cpu_percent": 10}]))
    assert normal["anomalous_processes"] == []
    # peste medie + 3 deviații, dar sub pragul absolut de 10%
    with closing(history._connect()) as conn_db, conn_db:
        conn_db.execute("DELETE FROM snapshots")
    insert_snapshots(7, lambda i: [{"name": "tiny.exe", "cpu_percent": 1}])
    small = build_flags(make_report(procs=[{"name": "tiny.exe", "pid": 8, "cpu_percent": 9}]))
    assert small["anomalous_processes"] == []


def test_baseline_ignores_processes_never_seen_before():
    insert_snapshots(7, chrome_usually_8_percent)
    flags = build_flags(make_report(procs=[{"name": "new.exe", "pid": 9, "cpu_percent": 90}]))
    assert flags["anomalous_processes"] == []


def test_baseline_is_off_with_less_than_three_days_of_history():
    insert_snapshots(2, chrome_usually_8_percent)
    flags = build_flags(make_report(procs=[{"name": "chrome.exe", "pid": 7, "cpu_percent": 60}]))
    assert flags["anomalous_processes"] == []
    assert "Anomaly detection is off" in flags["anomaly_detection"]
