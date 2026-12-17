"""Tests for scripts/system_health_monitor.py."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

from scripts import system_health_monitor as shm


def test_collect_metrics_has_required_keys_and_valid_ranges() -> None:
    metrics = shm.collect_metrics(top_n=3)

    expected_keys = {
        "timestamp",
        "cpu_percent",
        "memory_percent",
        "disk_percent",
        "process_count",
        "top_processes",
    }
    assert expected_keys.issubset(metrics.keys())
    assert isinstance(metrics["timestamp"], str) and metrics["timestamp"]
    assert 0.0 <= metrics["cpu_percent"] <= 100.0
    assert 0.0 <= metrics["memory_percent"] <= 100.0
    assert 0.0 <= metrics["disk_percent"] <= 100.0
    assert isinstance(metrics["process_count"], int) and metrics["process_count"] > 0
    assert isinstance(metrics["top_processes"], list)
    assert len(metrics["top_processes"]) <= 3
    for proc in metrics["top_processes"]:
        assert {"pid", "name", "memory_percent"}.issubset(proc.keys())


def test_evaluate_alerts_healthy_returns_empty() -> None:
    metrics = {
        "timestamp": "2026-12-17T12:00:00+00:00",
        "cpu_percent": 25.0,
        "memory_percent": 40.0,
        "disk_percent": 50.0,
        "process_count": 120,
        "top_processes": [],
    }
    thresholds = {"cpu": 80.0, "memory": 80.0, "disk": 85.0, "processes": 500}
    assert shm.evaluate_alerts(metrics, thresholds) == []


def test_evaluate_alerts_triggers_for_each_breached_threshold() -> None:
    metrics = {
        "timestamp": "2026-12-17T12:00:00+00:00",
        "cpu_percent": 92.5,
        "memory_percent": 88.0,
        "disk_percent": 91.2,
        "process_count": 650,
        "top_processes": [],
    }
    thresholds = {"cpu": 80.0, "memory": 80.0, "disk": 85.0, "processes": 500}
    alerts = shm.evaluate_alerts(metrics, thresholds)

    assert len(alerts) == 4
    joined = "\n".join(alerts).lower()
    assert "cpu" in joined
    assert "memory" in joined
    assert "disk" in joined
    assert "process" in joined


def test_run_once_healthy_exit_zero_and_logs(tmp_path: Path, monkeypatch) -> None:
    sample = {
        "timestamp": "2026-12-17T12:00:00+00:00",
        "cpu_percent": 15.0,
        "memory_percent": 30.0,
        "disk_percent": 45.0,
        "process_count": 90,
        "top_processes": [{"pid": 1, "name": "init", "memory_percent": 1.2}],
    }
    monkeypatch.setattr(shm, "collect_metrics", lambda disk_path=None, top_n=5: sample)

    log_file = tmp_path / "health.log"
    thresholds = {"cpu": 80.0, "memory": 80.0, "disk": 85.0, "processes": 500}
    metrics, alerts, code = shm.run_once(thresholds, log_file=str(log_file))

    assert code == 0
    assert alerts == []
    assert metrics == sample
    log_text = log_file.read_text(encoding="utf-8")
    assert "OK" in log_text or "HEALTHY" in log_text.upper()


def test_run_once_alert_exit_one_and_logs(tmp_path: Path, monkeypatch) -> None:
    sample = {
        "timestamp": "2026-12-17T12:00:00+00:00",
        "cpu_percent": 95.0,
        "memory_percent": 85.0,
        "disk_percent": 90.0,
        "process_count": 700,
        "top_processes": [{"pid": 42, "name": "worker", "memory_percent": 12.5}],
    }
    monkeypatch.setattr(shm, "collect_metrics", lambda disk_path=None, top_n=5: sample)

    log_file = tmp_path / "alerts.log"
    thresholds = {"cpu": 80.0, "memory": 80.0, "disk": 85.0, "processes": 500}
    metrics, alerts, code = shm.run_once(thresholds, log_file=str(log_file))

    assert code == 1
    assert len(alerts) == 4
    assert metrics == sample
    log_text = log_file.read_text(encoding="utf-8")
    assert "ALERT" in log_text.upper()
    assert "95.0" in log_text


def test_psutil_access_denied_is_skipped_cleanly(monkeypatch) -> None:
    class FakeAccessDenied(Exception):
        pass

    class FakeNoSuchProcess(Exception):
        pass

    class FakeZombieProcess(Exception):
        pass

    class FakeProc:
        def __init__(self, pid: int, name: str, mem: float, err: Exception | None = None):
            self.pid = pid
            self._info = {"pid": pid, "name": name, "memory_percent": mem}
            self._err = err

        @property
        def info(self) -> dict:
            if self._err is not None:
                raise self._err
            return self._info

    fake_psutil = types.SimpleNamespace(
        AccessDenied=FakeAccessDenied,
        NoSuchProcess=FakeNoSuchProcess,
        ZombieProcess=FakeZombieProcess,
        cpu_percent=lambda interval=0.1: 22.5,
        virtual_memory=lambda: types.SimpleNamespace(percent=55.5),
        disk_usage=lambda path: types.SimpleNamespace(percent=40.2),
        process_iter=lambda attrs=None: [
            FakeProc(10, "python", 3.5),
            FakeProc(11, "protected", 0.0, err=FakeAccessDenied("denied")),
            FakeProc(12, "gone", 0.0, err=FakeNoSuchProcess("gone")),
        ],
    )
    monkeypatch.setattr(shm, "psutil", fake_psutil)

    metrics = shm.collect_metrics(top_n=5)
    assert metrics["cpu_percent"] == 22.5
    assert metrics["memory_percent"] == 55.5
    assert metrics["disk_percent"] == 40.2
    assert metrics["process_count"] == 1
    assert metrics["top_processes"] == [
        {"pid": 10, "name": "python", "memory_percent": 3.5}
    ]


def test_linux_proc_fallback_reads_proc_files(tmp_path: Path, monkeypatch) -> None:
    proc_dir = tmp_path / "proc"
    proc_dir.mkdir()
    (proc_dir / "stat").write_text(
        "cpu  100 0 50 850 0 0 0 0 0 0\ncpu0 100 0 50 850 0 0 0 0 0 0\n",
        encoding="utf-8",
    )
    (proc_dir / "meminfo").write_text(
        "MemTotal:       1000000 kB\nMemFree:        200000 kB\nMemAvailable:   400000 kB\n",
        encoding="utf-8",
    )
    p1 = proc_dir / "101"
    p1.mkdir()
    (p1 / "comm").write_text("wisecow\n", encoding="utf-8")
    (p1 / "status").write_text("Name:\twisecow\nVmRSS:\t   50000 kB\n", encoding="utf-8")

    p2 = proc_dir / "102"
    p2.mkdir()
    (p2 / "comm").write_text("sshd\n", encoding="utf-8")
    (p2 / "status").write_text("Name:\tsshd\nVmRSS:\t   10000 kB\n", encoding="utf-8")

    monkeypatch.setattr(shm, "psutil", None)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(shm, "PROC_ROOT", proc_dir)
    monkeypatch.setattr(shm.time, "sleep", lambda _: None)

    metrics = shm.collect_metrics(disk_path=str(tmp_path), top_n=1)
    assert metrics["memory_percent"] == 60.0
    assert metrics["process_count"] == 2
    assert len(metrics["top_processes"]) == 1
    assert metrics["top_processes"][0]["name"] == "wisecow"
    assert metrics["top_processes"][0]["pid"] == 101
    assert metrics["top_processes"][0]["memory_percent"] == 5.0


def test_cli_once_json_output_and_exit_code(tmp_path: Path, monkeypatch, capsys) -> None:
    sample_ok = {
        "timestamp": "2026-12-17T12:00:00+00:00",
        "cpu_percent": 10.0,
        "memory_percent": 20.0,
        "disk_percent": 30.0,
        "process_count": 50,
        "top_processes": [],
    }
    monkeypatch.setattr(shm, "collect_metrics", lambda disk_path=None, top_n=5: sample_ok)

    log_file = tmp_path / "cli.log"
    exit_code = shm.main(
        [
            "--once",
            "--json",
            "--cpu-threshold",
            "80",
            "--mem-threshold",
            "80",
            "--disk-threshold",
            "85",
            "--proc-threshold",
            "500",
            "--log-file",
            str(log_file),
        ]
    )
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert payload["status"] == "healthy"
    assert payload["alerts"] == []
    assert payload["metrics"]["cpu_percent"] == 10.0

    exit_code_alert = shm.main(["--once", "--json", "--cpu-threshold", "5"])
    captured_alert = capsys.readouterr()
    payload_alert = json.loads(captured_alert.out)

    assert exit_code_alert == 1
    assert payload_alert["status"] == "alert"
    assert len(payload_alert["alerts"]) == 1
