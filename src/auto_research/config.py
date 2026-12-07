from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]


def now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    import secrets

    return f"{prefix}_{secrets.token_hex(6)}"


class Settings:
    def __init__(self, config_path: str | Path | None = None):
        self.root = Path(os.environ.get("AR_ROOT", ROOT)).resolve()
        self.config_path = Path(config_path or os.environ.get("AR_CONFIG", self.root / "configs" / "default.yaml"))
        raw: dict[str, Any] = {}
        if self.config_path.exists():
            raw = yaml.safe_load(self.config_path.read_text(encoding="utf-8")) or {}
        self.raw = raw
        app = raw.get("app", {})
        web = raw.get("web", {})
        self.data_dir = Path(os.environ.get("AR_DATA_DIR", app.get("data_dir", "./runs")))
        if not self.data_dir.is_absolute():
            self.data_dir = (self.root / self.data_dir).resolve()
        self.db_path = Path(os.environ.get("AR_DB_PATH", self.data_dir / "auto_research.db"))
        self.artifacts_dir = self.data_dir / "artifacts"
        self.workspaces_dir = self.data_dir / "workspaces"
        self.bridge_dir = self.data_dir / "bridge"
        self.logs_dir = self.data_dir / "logs"
        self.reports_dir = self.data_dir / "reports"
        self.backups_dir = self.data_dir / "backups"
        self.web_dist = self.root / "web" / "dist"
        self.projects_dir = self.root / "projects"

        self.host = os.environ.get("AR_HOST", web.get("host", "127.0.0.1"))
        self.port = int(os.environ.get("AR_PORT", web.get("port", 8080)))
        self.lan_enabled = bool(int(os.environ.get("AR_LAN", "0"))) or bool(web.get("lan_enabled", False))
        cidrs_env = os.environ.get("AR_ALLOWED_CIDRS", "")
        self.allowed_lan_cidrs = [x.strip() for x in cidrs_env.split(",") if x.strip()] or list(web.get("allowed_lan_cidrs") or [])
        self.authentication_required = bool(web.get("authentication_required", True))
        self.session_ttl_hours = int(web.get("session_ttl_hours", 12))
        self.secure_cookie = bool(web.get("secure_cookie", False))
        self.session_cookie = raw.get("security", {}).get("session_cookie", "arl_session")
        self.csrf_header = raw.get("security", {}).get("csrf_header", "X-CSRF-Token")
        self.login_rate_limit = int(os.environ.get("AR_LOGIN_RATE_LIMIT", raw.get("security", {}).get("login_rate_limit_per_minute", 10)))
        self.allowed_hosts = list(raw.get("security", {}).get("allowed_hosts") or [])

        research = raw.get("research", {})
        self.exploration_ratio = float(research.get("exploration_ratio", 0.3))
        self.no_progress_window = int(research.get("no_progress_window", 4))
        self.verification_seeds = list(research.get("verification_seeds", [11, 29, 47]))
        self.holdout_once = bool(research.get("holdout_once", True))

        execution = raw.get("execution", {})
        self.sandbox_mode = execution.get("sandbox", "process_isolation_data_only")
        self.execution_timeout = int(execution.get("timeout_seconds", 600))
        self.gpu_concurrency = int(execution.get("gpu_concurrency", 1))
        self.gpu_reserve_mib = int(execution.get("gpu_reserve_mib", 1024))
        self.max_artifact_bytes = int(execution.get("max_artifact_mb", 64)) * 1024 * 1024

        self.budget_defaults = raw.get("budget", {})

    def ensure_dirs(self) -> None:
        for p in (
            self.data_dir,
            self.artifacts_dir,
            self.workspaces_dir,
            self.bridge_dir,
            self.logs_dir,
            self.reports_dir,
            self.backups_dir,
        ):
            p.mkdir(parents=True, exist_ok=True)

    def public_dict(self) -> dict[str, Any]:
        return {
            "name": self.raw.get("app", {}).get("name", "Auto Research Lab"),
            "root": str(self.root),
            "data_dir": str(self.data_dir),
            "web": {
                "host": self.host,
                "port": self.port,
                "lan_enabled": self.lan_enabled,
                "allowed_lan_cidrs": self.allowed_lan_cidrs,
            },
            "sandbox_mode": self.sandbox_mode,
            "gpu_concurrency": self.gpu_concurrency,
            "gpu_reserve_mib": self.gpu_reserve_mib,
            "execution_timeout": self.execution_timeout,
        }


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
        _settings.ensure_dirs()
    return _settings
