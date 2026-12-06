from __future__ import annotations

import csv
import shutil
import subprocess
from pathlib import Path
from typing import Any

import psutil

from . import db
from .config import get_settings, now_iso

NVML_FIELDS = "utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw"


def _nvidia_smi() -> str | None:
    return shutil.which("nvidia-smi") or (r"C:\Windows\System32\nvidia-smi.exe" if Path(r"C:\Windows\System32\nvidia-smi.exe").exists() else None)


def gpu_sample() -> dict[str, Any]:
    exe = _nvidia_smi()
    if not exe:
        return {"available": False, "error": "nvidia-smi not found"}
    try:
        proc = subprocess.run(
            [exe, f"--query-gpu={NVML_FIELDS}", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8, encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0:
            return {"available": False, "error": (proc.stderr or "nvidia-smi failed").strip()[:300]}
        row = next(csv.reader([proc.stdout.strip().splitlines()[0]]))
        vals = [v.strip() for v in row]
        return {
            "available": True,
            "util_pct": float(vals[0]),
            "mem_used_mib": float(vals[1]),
            "mem_total_mib": float(vals[2]),
            "temp_c": float(vals[3]),
            "power_w": float(vals[4]) if vals[4] not in {"[N/A]", "N/A", ""} else None,
        }
    except (subprocess.SubprocessError, StopIteration, ValueError, IndexError) as exc:
        return {"available": False, "error": str(exc)[:300]}


def sample() -> dict[str, Any]:
    settings = get_settings()
    vm = psutil.virtual_memory()
    du = psutil.disk_usage(str(settings.data_dir.anchor or "C:\\"))
    gpu = gpu_sample()
    row = {
        "ts": now_iso(),
        "cpu_pct": psutil.cpu_percent(interval=None),
        "ram_pct": vm.percent,
        "ram_used_mb": round(vm.used / 1024 / 1024, 1),
        "disk_free_gb": round(du.free / 1024 / 1024 / 1024, 2),
        "gpu_util": gpu.get("util_pct") if gpu.get("available") else None,
        "gpu_mem_used_mb": gpu.get("mem_used_mib") if gpu.get("available") else None,
        "gpu_mem_total_mb": gpu.get("mem_total_mib") if gpu.get("available") else None,
        "gpu_temp_c": gpu.get("temp_c") if gpu.get("available") else None,
        "gpu_power_w": gpu.get("power_w") if gpu.get("available") else None,
        "source": "psutil+nvidia-smi",
        "available": {
            "cpu": True,
            "ram": True,
            "disk": True,
            "gpu": bool(gpu.get("available")),
            "gpu_error": gpu.get("error"),
        },
        "processes": _top_processes(),
    }
    return row


def _top_processes() -> list[dict[str, Any]]:
    procs = []
    for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
        try:
            info = p.info
            if (info.get("cpu_percent") or 0) > 1 or (info.get("memory_percent") or 0) > 1:
                procs.append(
                    {
                        "pid": info["pid"],
                        "name": info["name"],
                        "cpu_pct": round(info.get("cpu_percent") or 0, 1),
                        "mem_pct": round(info.get("memory_percent") or 0, 1),
                    }
                )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    procs.sort(key=lambda x: (x["cpu_pct"], x["mem_pct"]), reverse=True)
    return procs[:8]


def store_sample() -> dict[str, Any]:
    row = sample()
    db.get_conn().execute(
        """INSERT INTO resource_samples(ts,cpu_pct,ram_pct,ram_used_mb,gpu_util,gpu_mem_used_mb,gpu_mem_total_mb,
           gpu_temp_c,gpu_power_w,disk_free_gb,source,available_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            row["ts"], row["cpu_pct"], row["ram_pct"], row["ram_used_mb"], row["gpu_util"],
            row["gpu_mem_used_mb"], row["gpu_mem_total_mb"], row["gpu_temp_c"], row["gpu_power_w"],
            row["disk_free_gb"], row["source"], db.json_dump(row["available"]),
        ),
    )
    return row


def latest() -> dict[str, Any]:
    row = db.query_one("SELECT * FROM resource_samples ORDER BY id DESC LIMIT 1")
    if not row:
        return sample()
    row["available"] = db.json_load(row.pop("available_json"), {})
    return row


def series(minutes: int = 60) -> list[dict[str, Any]]:
    from datetime import datetime, timedelta, timezone

    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=max(1, minutes))).isoformat(
        timespec="milliseconds"
    ).replace("+00:00", "Z")
    rows = db.query(
        "SELECT * FROM resource_samples WHERE ts >= ? ORDER BY id ASC",
        (cutoff,),
    )
    for r in rows:
        r["available"] = db.json_load(r.pop("available_json"), {})
    return rows


def gpu_free_mib() -> float | None:
    g = gpu_sample()
    if not g.get("available"):
        return None
    return g["mem_total_mib"] - g["mem_used_mib"]


def gpu_admission(estimated_peak_mib: float | None = None) -> tuple[bool, str]:
    settings = get_settings()
    free = gpu_free_mib()
    if free is None:
        return False, "GPU telemetry unavailable"
    need = (estimated_peak_mib or 0) + settings.gpu_reserve_mib
    if free < need:
        return False, f"insufficient free VRAM: {free:.0f} MiB < {need:.0f} MiB (reserve {settings.gpu_reserve_mib} MiB)"
    return True, f"admission ok: {free:.0f} MiB free"
