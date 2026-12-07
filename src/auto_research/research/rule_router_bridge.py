"""Small, dependency-light bridge to the trusted rule-router evaluator.

The research builder uses this for preflight and preparation so it does not
import the research engine (and never starts a research loop).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from ..config import ROOT
from ..evaluation.rule_router import BASELINE_CONFIG


def run_rule_router_eval(
    workspace: Path,
    *,
    split: str = "dev",
    bootstrap_rounds: int = 20,
    bootstrap_seed: int = 11,
    seed: int = 20261206,
    timeout: int = 60,
    config: dict[str, Any] | None = None,
    allow_holdout: bool = False,
) -> dict[str, Any]:
    workspace.mkdir(parents=True, exist_ok=True)
    cfg_path = workspace / "candidate.json"
    out_path = workspace / "result.json"
    cfg_path.write_text(json.dumps(config or BASELINE_CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")
    if out_path.exists():
        out_path.unlink()
    cmd = [
        sys.executable, "-m", "auto_research.experiments.runner",
        "--config", str(cfg_path), "--split", split,
        "--seed", str(seed), "--bootstrap-rounds", str(max(20, min(1000, bootstrap_rounds))),
        "--bootstrap-seed", str(bootstrap_seed), "--out", str(out_path),
    ]
    env = {
        "PYTHONPATH": str(ROOT / "src"),
        "PYTHONIOENCODING": "utf-8",
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "PATH": os.environ.get("PATH", ""),
        "TEMP": os.environ.get("TEMP", str(workspace)),
        "TMP": os.environ.get("TMP", str(workspace)),
        "USERPROFILE": os.environ.get("USERPROFILE", ""),
    }
    if allow_holdout:
        env["AR_ALLOW_HOLDOUT"] = "1"
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd, cwd=str(workspace), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False, "exit_code": None, "duration_s": round(time.perf_counter() - t0, 3),
            "result": None, "stdout": "", "stderr": f"timeout after {timeout}s",
            "command": " ".join(cmd), "workdir": str(workspace),
        }
    result = None
    if out_path.exists():
        try:
            result = json.loads(out_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            result = None
    return {
        "ok": proc.returncode == 0 and isinstance(result, dict),
        "exit_code": proc.returncode,
        "duration_s": round(time.perf_counter() - t0, 3),
        "result": result,
        "stdout": (proc.stdout or "")[-6000:],
        "stderr": (proc.stderr or "")[-6000:],
        "command": " ".join(cmd),
        "workdir": str(workspace),
    }