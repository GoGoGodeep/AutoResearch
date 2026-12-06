from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

GIT_CANDIDATES = [
    os.environ.get("AR_GIT"),
    r"C:\Users\Admin\.qwenworkcn\qxc\runtime\git\cmd\git.exe",
]


def git_exe() -> str | None:
    for cand in GIT_CANDIDATES:
        if cand and Path(cand).exists():
            return cand
    return shutil.which("git")


def _run(repo: Path, args: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    exe = git_exe()
    if not exe:
        raise FileNotFoundError("git not available")
    return subprocess.run(
        [exe, "-C", str(repo), *args],
        capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


def _write_files(repo: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        target = (repo / rel).resolve()
        if repo.resolve() not in target.parents:
            raise ValueError(f"unsafe snapshot path: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def ensure_repo(repo: Path, files: dict[str, str], message: str = "baseline") -> dict[str, Any]:
    repo.mkdir(parents=True, exist_ok=True)
    exe = git_exe()
    if not exe:
        digest = hashlib.sha256(
            json.dumps(files, sort_keys=True).encode("utf-8")
        ).hexdigest()
        _write_files(repo, files)
        return {"git": False, "commit": f"sha256:{digest}", "branch": "filesystem", "note": "git unavailable"}
    try:
        if not (repo / ".git").exists():
            p = _run(repo.parent, ["init", "-b", "main", str(repo)])
            if p.returncode != 0:
                _run(repo, ["init"])
                _run(repo, ["checkout", "-b", "main"])
        _run(repo, ["config", "user.name", "Auto Research Lab"])
        _run(repo, ["config", "user.email", "autoresearch@localhost"])
        _write_files(repo, files)
        _run(repo, ["add", "-A"])
        p = _run(repo, ["commit", "-m", message])
        if p.returncode != 0 and "nothing to commit" not in (p.stdout + p.stderr):
            return {"git": True, "commit": _rev(repo), "branch": "main", "error": p.stderr.strip()[:500]}
        return {"git": True, "commit": _rev(repo), "branch": "main"}
    except (subprocess.SubprocessError, OSError) as exc:
        digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()
        _write_files(repo, files)
        return {"git": False, "commit": f"sha256:{digest}", "branch": "filesystem", "error": str(exc)[:500]}


def commit_candidate(repo: Path, experiment_id: str, files: dict[str, str], message: str) -> dict[str, Any]:
    exe = git_exe()
    if not exe or not (repo / ".git").exists():
        digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()
        _write_files(repo, files)
        return {"git": False, "commit": f"sha256:{digest}", "branch": "filesystem"}
    branch = f"exp/{experiment_id}"
    try:
        p = _run(repo, ["checkout", "-B", branch, "main"])
        if p.returncode != 0:
            return {"git": True, "commit": _rev(repo), "branch": "main", "error": p.stderr.strip()[:500]}
        _write_files(repo, files)
        _run(repo, ["add", "-A"])
        c = _run(repo, ["commit", "-m", message])
        commit = _rev(repo)
        _run(repo, ["checkout", "main"])
        return {"git": True, "commit": commit, "branch": branch, "commit_error": None if c.returncode == 0 else c.stderr.strip()[:300]}
    except (subprocess.SubprocessError, OSError) as exc:
        return {"git": False, "commit": "", "branch": branch, "error": str(exc)[:500]}


def _rev(repo: Path) -> str:
    p = _run(repo, ["rev-parse", "HEAD"])
    return p.stdout.strip() if p.returncode == 0 else ""


def show_config(repo: Path, commit: str, path: str) -> str | None:
    if not git_exe() or not commit or not (repo / ".git").exists():
        return None
    p = _run(repo, ["show", f"{commit}:{path}"])
    return p.stdout if p.returncode == 0 else None