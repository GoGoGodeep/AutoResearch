"""Phase 0 harness discovery.

Only installation facts, versions, process presence and observable files are
recorded as *verified*. Execution capabilities are marked unverified until a
real task round-trip is completed by the user. No auth databases, tokens or
private cookies are read.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import psutil

from ..config import now_iso
from ..db import get_conn, json_dump
from .verification import apply_verification

PRODUCTS: dict[str, dict[str, Any]] = {
    "workbuddy": {
        "display_name": "WorkBuddy",
        "exe_candidates": [r"D:\workbuddy\WorkBuddy.exe", r"D:\workbuddy\versions\5.12.3\WorkBuddy-app.exe"],
        "process_names": {"WorkBuddy.exe", "WorkBuddy-app.exe"},
        "version_dirs": [r"D:\workbuddy\versions"],
        "config_dir": os.path.expanduser(r"~\.workbuddy"),
        "cli": r"D:\workbuddy\versions\5.12.3\resources\app.asar.unpacked\cli\bin\codebuddy",
        "mode": "file/mcp pull (candidate)",
        "docs": "https://www.workbuddy.cn/docs/cli/sdk",
    },
    "qwen_work": {
        "display_name": "千问工作",
        "exe_candidates": [
            r"D:\QwenCode\QwenWorkCN\2.4.4-26120201\QwenWorkCN.exe",
            os.path.expanduser(r"~\AppData\Local\Programs\QwenWorkCN\QwenWorkCN.exe"),
        ],
        "process_names": {"QwenWorkCN.exe", "qwenworkhelper.exe"},
        "version_dirs": [r"D:\QwenCode\QwenWorkCN"],
        "config_dir": os.path.expanduser(r"~\AppData\Roaming\QwenWorkCN"),
        "cli": None,
        "mode": "mcp pull / file handoff (candidate)",
        "docs": "https://docs.qwenwork.cn/product-introduction",
    },
    "doubao_work": {
        "display_name": "豆包工作",
        "exe_candidates": [r"D:\DoubaoWork\app\DoubaoWork.exe", r"D:\DoubaoWork\DoubaoWork.exe"],
        "process_names": {"DoubaoWork.exe"},
        "version_dirs": [r"D:\DoubaoWork"],
        "config_dir": os.path.expanduser(r"~\AppData\Roaming\DoubaoWork"),
        "cli": None,
        "mode": "file handoff / task mode (candidate)",
        "docs": "https://open.doubao.com/document",
    },
}


def _registry_version(match: str) -> str | None:
    try:
        import winreg

        keys = [
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for root, path in keys:
            try:
                with winreg.OpenKey(root, path) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            sub = winreg.EnumKey(k, i)
                            with winreg.OpenKey(k, sub) as sk:
                                name = winreg.QueryValueEx(sk, "DisplayName")[0]
                                if match.lower() in str(name).lower():
                                    return str(winreg.QueryValueEx(sk, "DisplayVersion")[0])
                        except OSError:
                            continue
            except OSError:
                continue
    except ImportError:
        return None
    return None


def _version_from_dirs(dirs: list[str]) -> str | None:
    versions = []
    for d in dirs:
        p = Path(d)
        if p.exists():
            for child in p.iterdir():
                if child.is_dir():
                    try:
                        parts = child.name.split(".")
                        if parts[0].isdigit():
                            versions.append(tuple(int(x) for x in parts[:3] if x.isdigit()))
                    except ValueError:
                        continue
    if not versions:
        return None
    return ".".join(str(x) for x in sorted(versions)[-1])


def _processes(names: set[str]) -> list[dict[str, Any]]:
    found = []
    for proc in psutil.process_iter(["pid", "name", "create_time"]):
        try:
            if proc.info.get("name") in names:
                found.append({"pid": proc.info["pid"], "name": proc.info["name"]})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return found
 
 
def _cap(status: str, evidence: str, note: str = "") -> dict[str, Any]:
    return {"status": status, "evidence": evidence, "note": note, "checked_at": now_iso()}


def discover_provider(provider: str) -> dict[str, Any]:
    spec = PRODUCTS[provider]
    exe = next((Path(p) for p in spec["exe_candidates"] if Path(p).exists()), None)
    running = _processes(spec["process_names"])
    version = None
    if provider == "workbuddy":
        version = _version_from_dirs(spec["version_dirs"]) or _registry_version("WorkBuddy")
    elif provider == "qwen_work":
        try:
            v = json.loads(Path(os.path.expanduser(r"~\AppData\Roaming\QwenWorkCN\versions.json")).read_text(encoding="utf-8"))
            version = v.get("qoderwork")
        except (OSError, json.JSONDecodeError):
            version = _registry_version("千问")
    elif provider == "doubao_work":
        version = _registry_version("豆包工作") or _registry_version("Doubao")
    cli = Path(spec["cli"]) if spec.get("cli") else None
    config_dir = Path(spec["config_dir"])
    caps = {
        "installation": _cap("verified", str(exe)) if exe else _cap("blocked", "executable not found"),
        "version": _cap("verified", f"version={version}") if version else _cap("unverified", "version unavailable"),
        "process_running": _cap("verified", f"pids={[p['pid'] for p in running]}") if running else _cap("verified", "not running"),
        "cli_present": _cap("verified", str(cli)) if cli and cli.exists() else _cap("unsupported", "no product CLI detected"),
        "config_dir_present": _cap("verified", str(config_dir)) if config_dir.exists() else _cap("unverified", "config directory not found"),
        "mcp_pull": _cap(
            "unverified",
            "product-level MCP support not exercised",
            "需要用户在客户端导入本项目 MCP server 并完成一次 claim/submit 往返",
        ),
        "official_push": _cap("blocked", "no verified official push interface for this desktop product"),
        "scheduled_pull": _cap("unverified", "official scheduled task support not exercised"),
        "file_handoff": _cap("unverified", "bridge is ready; desktop agent file access not yet proven"),
        "local_file_access": _cap("unverified", "requires supervised PoC in an authorized workspace"),
        "local_gpu_access": _cap("unverified", "not tested; GPU experiments run under engine control"),
        "cancel": _cap("unsupported", "no verified external cancellation API", "本地只能停止派发并撤销结果提交权限"),
        "usage_tokens": _cap("unverified", "no public per-task token usage interface verified"),
        "non_interactive": _cap("unverified", "not tested; login/confirmation may require the user"),
    }
    verified_modes = []
    if (cli and cli.exists()):
        verified_modes.append("cli_present_not_executed")
    if config_dir.exists():
        verified_modes.append("config_dir_present")
    caps = apply_verification(provider, caps)
    for mode in ("mcp_pull", "file_handoff"):
        if caps.get(mode, {}).get("status") == "verified":
            verified_modes.append(mode)
    return {
        "provider": provider,
        "display_name": spec["display_name"],
        "version": version,
        "install_path": str(exe) if exe else None,
        "process_running": bool(running),
        "processes": running,
        "config_dir": str(config_dir) if config_dir.exists() else None,
        "cli": str(cli) if cli and cli.exists() else None,
        "candidate_mode": spec["mode"],
        "docs": spec["docs"],
        "capabilities": caps,
        "verified_modes": verified_modes,
        "checked_at": now_iso(),
        "notes": [
            "安装/版本/进程为实测事实；执行能力以能力表为准，未验证项默认禁用。",
            "未读取任何登录凭据、Cookie 或私有认证数据库。",
        ],
    }


def discover_all(store: bool = True) -> dict[str, Any]:
    results = {p: discover_provider(p) for p in PRODUCTS}
    if store:
        conn = get_conn()
        now = now_iso()
        for provider, data in results.items():
            conn.execute(
                """UPDATE harness_workers SET version=?, install_path=?, process_running=?, capabilities_json=?,
                   state=?, last_seen_at=?, updated_at=? WHERE provider=?""",
                (
                    data["version"], data["install_path"], 1 if data["process_running"] else 0,
                    json_dump({"capabilities": data["capabilities"], "modes": data["verified_modes"], "checked_at": data["checked_at"], "notes": data["notes"]}),
                    "running" if data["process_running"] else ("installed" if data["install_path"] else "not_found"),
                    now, now, provider,
                ),
            )
    return {"providers": results, "checked_at": now_iso()}


def registry_document() -> dict[str, Any]:
    return {
        "schema": "harness-capabilities.v1",
        "generated_at": now_iso(),
        "environment": {
            "os": "Windows 11 10.0.26200",
            "python": "3.12.12",
            "node": "22.19.0",
            "git": "2.52.0 (bundled, detected)",
            "docker": "not installed",
            "wsl": "not installed",
            "gpu": "NVIDIA GeForce RTX 5060 Ti 8GB, driver 610.88 / CUDA driver 13.3",
        },
        "products": discover_all(store=False)["providers"],
        "verification_policy": {
            "verified": "directly observed on this host",
            "unverified": "plausible but not exercised; disabled by default",
            "unsupported": "no supported interface found",
            "blocked": "requires user authorization, paid activation, or an unavailable prerequisite",
        },
    }