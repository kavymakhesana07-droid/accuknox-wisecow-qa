"""System Health Monitoring CLI (Problem Statement 2 — Objective 1).

Monitors CPU usage (%), memory usage (%), disk usage (%), and running
processes across Linux and Windows. Uses ``psutil`` when installed and falls
back cleanly to pure standard-library OS probes (Linux ``/proc`` and Windows
``ctypes`` Win32 APIs) when ``psutil`` is unavailable.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import psutil  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional dependency
    psutil = None  # type: ignore[assignment]

PROC_ROOT = Path("/proc")


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _default_disk_path() -> str:
    return os.path.abspath(os.sep)


def _append_log(log_file: str | None, lines: list[str]) -> None:
    if not log_file:
        return
    target = Path(log_file)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        for line in lines:
            fh.write(f"{line}\n")


# ---------------------------------------------------------------------------
# Optional psutil collector
# ---------------------------------------------------------------------------
def _collect_with_psutil(disk_path: str, top_n: int) -> dict[str, Any]:
    cpu_percent = round(float(psutil.cpu_percent(interval=0.1)), 2)
    memory_percent = round(float(psutil.virtual_memory().percent), 2)
    disk_percent = round(float(psutil.disk_usage(disk_path).percent), 2)

    processes: list[dict[str, Any]] = []
    access_exc = getattr(psutil, "AccessDenied", PermissionError)
    missing_exc = getattr(psutil, "NoSuchProcess", ProcessLookupError)
    zombie_exc = getattr(psutil, "ZombieProcess", ProcessLookupError)

    for proc in psutil.process_iter(["pid", "name", "memory_percent"]):
        try:
            info = proc.info
            processes.append(
                {
                    "pid": int(info.get("pid") or 0),
                    "name": str(info.get("name") or "unknown"),
                    "memory_percent": round(float(info.get("memory_percent") or 0.0), 2),
                }
            )
        except (access_exc, missing_exc, zombie_exc, OSError, ValueError):
            continue

    processes.sort(key=lambda item: item["memory_percent"], reverse=True)
    return {
        "timestamp": _utc_timestamp(),
        "cpu_percent": cpu_percent,
        "memory_percent": memory_percent,
        "disk_percent": disk_percent,
        "process_count": len(processes),
        "top_processes": processes[: max(0, top_n)],
    }


# ---------------------------------------------------------------------------
# Pure-stdlib Linux /proc collector
# ---------------------------------------------------------------------------
def _read_linux_cpu_times(proc_root: Path) -> tuple[int, int]:
    stat_line = (proc_root / "stat").read_text(encoding="utf-8").splitlines()[0]
    parts = stat_line.split()
    values = [int(x) for x in parts[1:]]
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    total = sum(values)
    return idle, total


def _read_linux_meminfo_kb(proc_root: Path) -> tuple[int, int]:
    meminfo: dict[str, int] = {}
    for line in (proc_root / "meminfo").read_text(encoding="utf-8").splitlines():
        if ":" not in line:
            continue
        key, raw_val = line.split(":", 1)
        tokens = raw_val.strip().split()
        if tokens and tokens[0].isdigit():
            meminfo[key] = int(tokens[0])

    total_kb = meminfo.get("MemTotal", 0)
    if "MemAvailable" in meminfo:
        avail_kb = meminfo["MemAvailable"]
    else:
        avail_kb = (
            meminfo.get("MemFree", 0)
            + meminfo.get("Buffers", 0)
            + meminfo.get("Cached", 0)
        )
    return total_kb, avail_kb


def _parse_vmrss_kb(status_text: str) -> int:
    for line in status_text.splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split(":", 1)[1].strip().split()
            if parts and parts[0].isdigit():
                return int(parts[0])
    return 0


def _collect_linux_stdlib(disk_path: str, top_n: int) -> dict[str, Any]:
    idle1, total1 = _read_linux_cpu_times(PROC_ROOT)
    time.sleep(0.1)
    idle2, total2 = _read_linux_cpu_times(PROC_ROOT)

    total_delta = total2 - total1
    idle_delta = idle2 - idle1
    cpu_percent = (
        round(max(0.0, min(100.0, ((total_delta - idle_delta) / total_delta) * 100.0)), 2)
        if total_delta > 0
        else 0.0
    )

    total_kb, avail_kb = _read_linux_meminfo_kb(PROC_ROOT)
    memory_percent = (
        round(max(0.0, min(100.0, ((total_kb - avail_kb) / total_kb) * 100.0)), 2)
        if total_kb > 0
        else 0.0
    )

    disk = shutil.disk_usage(disk_path)
    disk_percent = round((disk.used / disk.total) * 100.0, 2) if disk.total > 0 else 0.0

    processes: list[dict[str, Any]] = []
    for entry in PROC_ROOT.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            name = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
            rss_kb = _parse_vmrss_kb(
                (entry / "status").read_text(encoding="utf-8", errors="replace")
            )
        except (FileNotFoundError, PermissionError, ProcessLookupError, OSError):
            continue

        mem_pct = round((rss_kb / total_kb) * 100.0, 2) if total_kb > 0 else 0.0
        processes.append(
            {
                "pid": pid,
                "name": name or f"pid-{pid}",
                "memory_percent": mem_pct,
            }
        )

    processes.sort(key=lambda item: item["memory_percent"], reverse=True)
    return {
        "timestamp": _utc_timestamp(),
        "cpu_percent": cpu_percent,
        "memory_percent": memory_percent,
        "disk_percent": disk_percent,
        "process_count": len(processes),
        "top_processes": processes[: max(0, top_n)],
    }


# ---------------------------------------------------------------------------
# Pure-stdlib Windows ctypes collector
# ---------------------------------------------------------------------------
class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.wintypes.DWORD),
        ("dwMemoryLoad", ctypes.wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("sullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class _ProcessEntry32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.wintypes.DWORD),
        ("cntUsage", ctypes.wintypes.DWORD),
        ("th32ProcessID", ctypes.wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", ctypes.wintypes.DWORD),
        ("cntThreads", ctypes.wintypes.DWORD),
        ("th32ParentProcessID", ctypes.wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("szExeFile", ctypes.wintypes.WCHAR * 260),
    ]


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.wintypes.DWORD),
        ("PageFaultCount", ctypes.wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _filetime_to_int(ft: ctypes.wintypes.FILETIME) -> int:
    return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)


def _read_windows_system_times(kernel32: Any) -> tuple[int, int, int]:
    idle = ctypes.wintypes.FILETIME()
    kernel = ctypes.wintypes.FILETIME()
    user = ctypes.wintypes.FILETIME()
    if not kernel32.GetSystemTimes(
        ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
    ):
        return 0, 0, 0
    return _filetime_to_int(idle), _filetime_to_int(kernel), _filetime_to_int(user)


def _configure_kernel32() -> Any:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    kernel32.GetSystemTimes.argtypes = [
        ctypes.POINTER(ctypes.wintypes.FILETIME),
        ctypes.POINTER(ctypes.wintypes.FILETIME),
        ctypes.POINTER(ctypes.wintypes.FILETIME),
    ]
    kernel32.GetSystemTimes.restype = ctypes.wintypes.BOOL

    kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MemoryStatusEx)]
    kernel32.GlobalMemoryStatusEx.restype = ctypes.wintypes.BOOL

    kernel32.CreateToolhelp32Snapshot.argtypes = [
        ctypes.wintypes.DWORD,
        ctypes.wintypes.DWORD,
    ]
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.wintypes.HANDLE

    kernel32.Process32FirstW.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(_ProcessEntry32W),
    ]
    kernel32.Process32FirstW.restype = ctypes.wintypes.BOOL

    kernel32.Process32NextW.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(_ProcessEntry32W),
    ]
    kernel32.Process32NextW.restype = ctypes.wintypes.BOOL

    kernel32.OpenProcess.argtypes = [
        ctypes.wintypes.DWORD,
        ctypes.wintypes.BOOL,
        ctypes.wintypes.DWORD,
    ]
    kernel32.OpenProcess.restype = ctypes.wintypes.HANDLE

    kernel32.K32GetProcessMemoryInfo.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(_ProcessMemoryCounters),
        ctypes.wintypes.DWORD,
    ]
    kernel32.K32GetProcessMemoryInfo.restype = ctypes.wintypes.BOOL

    kernel32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
    kernel32.CloseHandle.restype = ctypes.wintypes.BOOL
    return kernel32


def _collect_windows_stdlib(disk_path: str, top_n: int) -> dict[str, Any]:
    kernel32 = _configure_kernel32()

    idle1, kernel1, user1 = _read_windows_system_times(kernel32)
    time.sleep(0.1)
    idle2, kernel2, user2 = _read_windows_system_times(kernel32)

    total_delta = (kernel2 - kernel1) + (user2 - user1)
    idle_delta = idle2 - idle1
    cpu_percent = (
        round(max(0.0, min(100.0, ((total_delta - idle_delta) / total_delta) * 100.0)), 2)
        if total_delta > 0
        else 0.0
    )

    mem_stat = _MemoryStatusEx()
    mem_stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
    total_phys = 0
    memory_percent = 0.0
    if kernel32.GlobalMemoryStatusEx(ctypes.byref(mem_stat)) and mem_stat.ullTotalPhys > 0:
        total_phys = int(mem_stat.ullTotalPhys)
        used_phys = total_phys - int(mem_stat.ullAvailPhys)
        memory_percent = round((used_phys / total_phys) * 100.0, 2)

    disk = shutil.disk_usage(disk_path)
    disk_percent = round((disk.used / disk.total) * 100.0, 2) if disk.total > 0 else 0.0

    th32cs_snapprocess = 0x00000002
    process_query_limited_info = 0x1000
    invalid_handle = ctypes.wintypes.HANDLE(-1).value

    processes: list[dict[str, Any]] = []
    snap = kernel32.CreateToolhelp32Snapshot(th32cs_snapprocess, 0)
    if snap not in (None, 0, invalid_handle):
        try:
            entry = _ProcessEntry32W()
            entry.dwSize = ctypes.sizeof(_ProcessEntry32W)
            if kernel32.Process32FirstW(snap, ctypes.byref(entry)):
                while True:
                    pid = int(entry.th32ProcessID)
                    name = str(entry.szExeFile) or f"pid-{pid}"
                    mem_pct = 0.0
                    if pid > 0 and total_phys > 0:
                        handle = kernel32.OpenProcess(
                            process_query_limited_info, False, pid
                        )
                        if handle:
                            try:
                                pmc = _ProcessMemoryCounters()
                                pmc.cb = ctypes.sizeof(_ProcessMemoryCounters)
                                if kernel32.K32GetProcessMemoryInfo(
                                    handle, ctypes.byref(pmc), pmc.cb
                                ):
                                    mem_pct = round(
                                        (int(pmc.WorkingSetSize) / total_phys) * 100.0, 2
                                    )
                            finally:
                                kernel32.CloseHandle(handle)
                    processes.append(
                        {"pid": pid, "name": name, "memory_percent": mem_pct}
                    )
                    if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                        break
        finally:
            kernel32.CloseHandle(snap)

    processes.sort(key=lambda item: item["memory_percent"], reverse=True)
    return {
        "timestamp": _utc_timestamp(),
        "cpu_percent": cpu_percent,
        "memory_percent": memory_percent,
        "disk_percent": disk_percent,
        "process_count": len(processes),
        "top_processes": processes[: max(0, top_n)],
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def collect_metrics(top_n: int = 5, disk_path: str | None = None) -> dict[str, Any]:
    """Collect CPU, memory, disk, and process metrics for the local host."""
    target_disk = disk_path or _default_disk_path()
    if psutil is not None:
        return _collect_with_psutil(target_disk, top_n)
    if sys.platform.startswith("win"):
        return _collect_windows_stdlib(target_disk, top_n)
    return _collect_linux_stdlib(target_disk, top_n)


def evaluate_alerts(metrics: dict[str, Any], thresholds: dict[str, float]) -> list[str]:
    """Compare collected metrics against threshold limits and return alert messages."""
    alerts: list[str] = []

    cpu_thresh = thresholds.get("cpu")
    if cpu_thresh is not None and metrics["cpu_percent"] > cpu_thresh:
        alerts.append(
            f"ALERT: CPU usage {metrics['cpu_percent']:.1f}% exceeds threshold {cpu_thresh:.1f}%"
        )

    mem_thresh = thresholds.get("memory")
    if mem_thresh is not None and metrics["memory_percent"] > mem_thresh:
        alerts.append(
            f"ALERT: Memory usage {metrics['memory_percent']:.1f}% exceeds threshold {mem_thresh:.1f}%"
        )

    disk_thresh = thresholds.get("disk")
    if disk_thresh is not None and metrics["disk_percent"] > disk_thresh:
        alerts.append(
            f"ALERT: Disk usage {metrics['disk_percent']:.1f}% exceeds threshold {disk_thresh:.1f}%"
        )

    proc_thresh = thresholds.get("processes")
    if proc_thresh is not None and metrics["process_count"] > proc_thresh:
        alerts.append(
            f"ALERT: Process count {metrics['process_count']} exceeds threshold {int(proc_thresh)}"
        )

    return alerts


def run_once(
    thresholds: dict[str, float],
    log_file: str | None = None,
    as_json: bool = False,
    disk_path: str | None = None,
) -> tuple[dict[str, Any], list[str], int]:
    """Run a single metric collection and threshold check cycle."""
    metrics = collect_metrics(disk_path=disk_path)
    alerts = evaluate_alerts(metrics, thresholds)
    exit_code = 1 if alerts else 0
    status = "alert" if alerts else "healthy"

    ts = metrics["timestamp"]
    summary_line = (
        f"[{ts}] STATUS={status.upper()} "
        f"CPU={metrics['cpu_percent']:.1f}% "
        f"MEM={metrics['memory_percent']:.1f}% "
        f"DISK={metrics['disk_percent']:.1f}% "
        f"PROCS={metrics['process_count']}"
    )
    log_lines = [summary_line, *[f"[{ts}] {alert}" for alert in alerts]]
    _append_log(log_file, log_lines)

    if as_json:
        print(json.dumps({"status": status, "metrics": metrics, "alerts": alerts}))
    else:
        for line in log_lines:
            print(line)

    return metrics, alerts, exit_code


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Monitor system CPU, memory, disk usage, and running processes."
    )
    parser.add_argument("--cpu-threshold", type=float, default=80.0)
    parser.add_argument("--mem-threshold", type=float, default=80.0)
    parser.add_argument("--disk-threshold", type=float, default=85.0)
    parser.add_argument("--proc-threshold", type=int, default=500)
    parser.add_argument("--disk-path", type=str, default=None)
    parser.add_argument("--log-file", type=str, default=None)
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=float, default=5.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for system health monitoring."""
    args = _build_parser().parse_args(argv)
    thresholds: dict[str, float] = {
        "cpu": args.cpu_threshold,
        "memory": args.mem_threshold,
        "disk": args.disk_threshold,
        "processes": float(args.proc_threshold),
    }

    if args.once:
        _, _, exit_code = run_once(
            thresholds,
            disk_path=args.disk_path,
            log_file=args.log_file,
            as_json=args.as_json,
        )
        return exit_code

    last_code = 0
    try:
        while True:
            _, _, last_code = run_once(
                thresholds,
                disk_path=args.disk_path,
                log_file=args.log_file,
                as_json=args.as_json,
            )
            time.sleep(max(0.1, args.interval))
    except KeyboardInterrupt:
        return last_code


if __name__ == "__main__":
    raise SystemExit(main())
