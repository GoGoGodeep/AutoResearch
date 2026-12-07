from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

from .config import get_settings, new_id, now_iso

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'admin',
  created_at TEXT NOT NULL,
  last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash TEXT NOT NULL UNIQUE,
  csrf_token TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  ip TEXT,
  user_agent TEXT
);

CREATE TABLE IF NOT EXISTS api_tokens (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE,
  role TEXT NOT NULL DEFAULT 'worker',
  worker_provider TEXT,
  created_at TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'DRAFT',
  phase TEXT NOT NULL DEFAULT 'setup',
  goal_json TEXT NOT NULL DEFAULT '{}',
  config_json TEXT NOT NULL DEFAULT '{}',
  budget_json TEXT NOT NULL DEFAULT '{}',
  routing_json TEXT NOT NULL DEFAULT '{}',
  baseline_json TEXT NOT NULL DEFAULT '{}',
  final_json TEXT NOT NULL DEFAULT '{}',
  best_experiment_id TEXT,
  best_score REAL,
  verified_score REAL,
  current_branch_id TEXT,
  created_by TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  started_at TEXT,
  stopped_at TEXT,
  error TEXT,
  control TEXT NOT NULL DEFAULT '',
  worker_note TEXT,
  archived INTEGER NOT NULL DEFAULT 0,
  research_type TEXT NOT NULL DEFAULT 'algorithm_optimization',
  creation_mode TEXT NOT NULL DEFAULT 'legacy',
  protocol_json TEXT NOT NULL DEFAULT '{}',
  resources_json TEXT NOT NULL DEFAULT '{}',
  preflight_json TEXT NOT NULL DEFAULT '{}',
  builder_json TEXT NOT NULL DEFAULT '{}',
  protocol_version INTEGER NOT NULL DEFAULT 0,
  protocol_frozen_at TEXT,
  protocol_hash TEXT,
  workspace_ref TEXT
);

CREATE TABLE IF NOT EXISTS branches (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'active',
  is_primary INTEGER NOT NULL DEFAULT 0,
  workspace_ref TEXT,
  baseline_score REAL,
  best_score REAL,
  best_config_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hypotheses (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  branch_id TEXT,
  title TEXT NOT NULL,
  question TEXT NOT NULL DEFAULT '',
  motivation TEXT NOT NULL DEFAULT '',
  hypothesis TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '[]',
  method TEXT NOT NULL DEFAULT '',
  expected_improvement REAL,
  evaluation_method TEXT NOT NULL DEFAULT '',
  estimated_cost_json TEXT NOT NULL DEFAULT '{}',
  risk TEXT NOT NULL DEFAULT '',
  falsification_criteria TEXT NOT NULL DEFAULT '',
  novelty TEXT NOT NULL DEFAULT 'incremental',
  parent_refs_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'open',
  priority REAL NOT NULL DEFAULT 0,
  origin TEXT NOT NULL DEFAULT 'programmatic_strategy',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiment_plans (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  hypothesis_id TEXT,
  branch_id TEXT,
  name TEXT NOT NULL,
  control_json TEXT NOT NULL DEFAULT '{}',
  treatment_json TEXT NOT NULL DEFAULT '{}',
  variables_json TEXT NOT NULL DEFAULT '{}',
  metrics_json TEXT NOT NULL DEFAULT '{}',
  success_threshold REAL,
  seeds_json TEXT NOT NULL DEFAULT '[]',
  budget_json TEXT NOT NULL DEFAULT '{}',
  stop_conditions TEXT NOT NULL DEFAULT '',
  reproduce_cmd TEXT NOT NULL DEFAULT '',
  allowed_paths_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'planned',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiment_runs (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  experiment_id TEXT NOT NULL REFERENCES experiment_plans(id) ON DELETE CASCADE,
  attempt INTEGER NOT NULL DEFAULT 1,
  state TEXT NOT NULL DEFAULT 'queued',
  config_json TEXT NOT NULL DEFAULT '{}',
  commit_ref TEXT,
  seed INTEGER,
  command TEXT NOT NULL DEFAULT '',
  workspace TEXT NOT NULL DEFAULT '',
  started_at TEXT,
  finished_at TEXT,
  exit_code INTEGER,
  duration_s REAL,
  metrics_json TEXT NOT NULL DEFAULT '{}',
  checks_json TEXT NOT NULL DEFAULT '{}',
  stdout_ref TEXT,
  stderr_ref TEXT,
  error_class TEXT,
  resource_usage_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiment_results (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  run_id TEXT NOT NULL REFERENCES experiment_runs(id) ON DELETE CASCADE,
  experiment_id TEXT NOT NULL,
  baseline_score REAL,
  candidate_score REAL,
  improvement REAL,
  evaluation_valid INTEGER NOT NULL DEFAULT 0,
  constraints_satisfied INTEGER NOT NULL DEFAULT 0,
  statistical_confidence REAL,
  metrics_json TEXT NOT NULL DEFAULT '{}',
  checks_json TEXT NOT NULL DEFAULT '{}',
  limitations_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decisions (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  experiment_id TEXT NOT NULL,
  result_id TEXT NOT NULL,
  decision TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  evidence_refs_json TEXT NOT NULL DEFAULT '[]',
  decided_by TEXT NOT NULL DEFAULT 'decision_engine',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS findings (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  branch_id TEXT,
  experiment_id TEXT,
  title TEXT NOT NULL,
  statement TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'empirical',
  confidence REAL NOT NULL DEFAULT 0,
  evidence_refs_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'provisional',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS literature (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  url TEXT NOT NULL,
  published_at TEXT,
  source_type TEXT NOT NULL DEFAULT 'paper',
  summary TEXT NOT NULL DEFAULT '',
  relevance REAL,
  credibility TEXT NOT NULL DEFAULT 'unverified',
  verified INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS harness_workers (
  id TEXT PRIMARY KEY,
  provider TEXT NOT NULL UNIQUE,
  display_name TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'discover',
  state TEXT NOT NULL DEFAULT 'unknown',
  version TEXT,
  install_path TEXT,
  process_running INTEGER NOT NULL DEFAULT 0,
  capabilities_json TEXT NOT NULL DEFAULT '{}',
  config_json TEXT NOT NULL DEFAULT '{}',
  last_seen_at TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS harness_sessions (
  id TEXT PRIMARY KEY,
  worker_id TEXT NOT NULL,
  project_id TEXT,
  external_id TEXT,
  state TEXT NOT NULL DEFAULT 'created',
  context_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  last_active_at TEXT
);

CREATE TABLE IF NOT EXISTS agent_tasks (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  branch_id TEXT,
  experiment_id TEXT,
  role TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'QUEUED',
  objective TEXT NOT NULL,
  envelope_json TEXT NOT NULL DEFAULT '{}',
  assigned_worker_id TEXT,
  result_json TEXT NOT NULL DEFAULT '{}',
  priority INTEGER NOT NULL DEFAULT 0,
  attempts INTEGER NOT NULL DEFAULT 0,
  deadline_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_attempts (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL REFERENCES agent_tasks(id) ON DELETE CASCADE,
  attempt INTEGER NOT NULL,
  worker_id TEXT,
  state TEXT NOT NULL DEFAULT 'started',
  lease_id TEXT,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  error TEXT,
  result_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS leases (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL REFERENCES agent_tasks(id) ON DELETE CASCADE,
  worker_id TEXT,
  fencing_token INTEGER NOT NULL,
  issued_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS usage (
  id TEXT PRIMARY KEY,
  project_id TEXT,
  worker_id TEXT,
  task_id TEXT,
  input_tokens INTEGER,
  output_tokens INTEGER,
  estimated INTEGER NOT NULL DEFAULT 1,
  cost_usd REAL,
  wall_time_s REAL,
  source TEXT NOT NULL DEFAULT 'unknown',
  note TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS budget_reservations (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  amount_json TEXT NOT NULL DEFAULT '{}',
  state TEXT NOT NULL DEFAULT 'reserved',
  task_id TEXT,
  experiment_id TEXT,
  created_at TEXT NOT NULL,
  settled_at TEXT
);

CREATE TABLE IF NOT EXISTS resource_samples (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  cpu_pct REAL,
  ram_pct REAL,
  ram_used_mb REAL,
  gpu_util REAL,
  gpu_mem_used_mb REAL,
  gpu_mem_total_mb REAL,
  gpu_temp_c REAL,
  gpu_power_w REAL,
  disk_free_gb REAL,
  source TEXT NOT NULL DEFAULT 'psutil+nvidia-smi',
  available_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY,
  project_id TEXT,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  detail_json TEXT NOT NULL DEFAULT '{}',
  state TEXT NOT NULL DEFAULT 'pending',
  requested_by TEXT,
  decided_by TEXT,
  created_at TEXT NOT NULL,
  decided_at TEXT,
  expires_at TEXT
);

CREATE TABLE IF NOT EXISTS checkpoints (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  branch_id TEXT,
  state TEXT NOT NULL,
  payload_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS artifacts (
  id TEXT PRIMARY KEY,
  project_id TEXT,
  experiment_id TEXT,
  kind TEXT NOT NULL DEFAULT 'file',
  path TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  mime TEXT,
  immutable INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT NOT NULL UNIQUE,
  ts TEXT NOT NULL,
  project_id TEXT,
  task_id TEXT,
  type TEXT NOT NULL,
  severity TEXT NOT NULL DEFAULT 'info',
  payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  user_id TEXT,
  action TEXT NOT NULL,
  target TEXT,
  detail_json TEXT NOT NULL DEFAULT '{}',
  ip TEXT
);

CREATE TABLE IF NOT EXISTS research_memory (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  kind TEXT NOT NULL DEFAULT 'episodic',
  title TEXT NOT NULL,
  content TEXT NOT NULL,
  refs_json TEXT NOT NULL DEFAULT '[]',
  confidence REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'provisional',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  refs_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_documents (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  doc_type TEXT NOT NULL,
  title TEXT NOT NULL,
  content TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  state TEXT NOT NULL DEFAULT 'draft',
  sha256 TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'generated',
  created_by TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(project_id, doc_type, version)
);

CREATE TABLE IF NOT EXISTS planner_runs (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  provider TEXT,
  mode TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'queued',
  request_json TEXT NOT NULL DEFAULT '{}',
  plan_json TEXT NOT NULL DEFAULT '{}',
  validation_json TEXT NOT NULL DEFAULT '{}',
  task_id TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evaluator_protocols (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  version INTEGER NOT NULL,
  config_json TEXT NOT NULL DEFAULT '{}',
  validation_json TEXT NOT NULL DEFAULT '{}',
  state TEXT NOT NULL DEFAULT 'draft',
  hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  frozen_at TEXT,
  UNIQUE(project_id, version)
);

CREATE TABLE IF NOT EXISTS preflight_runs (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  passed INTEGER NOT NULL DEFAULT 0,
  protocol_hash TEXT,
  checks_json TEXT NOT NULL DEFAULT '[]',
  report_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_jobs (
  id TEXT PRIMARY KEY,
  project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
  source TEXT NOT NULL DEFAULT 'files',
  filename TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'parsed',
  parsed_json TEXT NOT NULL DEFAULT '{}',
  conflicts_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_spec_jobs (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  state TEXT NOT NULL DEFAULT 'UPLOADED',
  stage TEXT NOT NULL DEFAULT 'file_received',
  progress_json TEXT NOT NULL DEFAULT '{}',
  files_json TEXT NOT NULL DEFAULT '[]',
  source_json TEXT NOT NULL DEFAULT '{}',
  parsed_json TEXT NOT NULL DEFAULT '{}',
  provenance_json TEXT NOT NULL DEFAULT '[]',
  conflicts_json TEXT NOT NULL DEFAULT '[]',
  missing_json TEXT NOT NULL DEFAULT '{}',
  validation_json TEXT NOT NULL DEFAULT '{}',
  review_json TEXT NOT NULL DEFAULT '{}',
  semantic_json TEXT NOT NULL DEFAULT '{}',
  field_decisions_json TEXT NOT NULL DEFAULT '{}',
  diff_json TEXT NOT NULL DEFAULT '{}',
  version INTEGER NOT NULL DEFAULT 1,
  error TEXT,
  created_by TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  confirmed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_projects_state ON projects(state);
CREATE INDEX IF NOT EXISTS idx_hypotheses_project ON hypotheses(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_plans_project ON experiment_plans(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_runs_project ON experiment_runs(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_results_project ON experiment_results(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_findings_project ON findings(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_tasks_state ON agent_tasks(state, created_at);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON agent_tasks(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_events_seq ON events(seq);
CREATE INDEX IF NOT EXISTS idx_events_project ON events(project_id, seq);
CREATE INDEX IF NOT EXISTS idx_resources_ts ON resource_samples(ts);
CREATE INDEX IF NOT EXISTS idx_memory_project ON research_memory(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_documents_project ON project_documents(project_id, doc_type, version);
CREATE INDEX IF NOT EXISTS idx_planner_project ON planner_runs(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_evaluators_project ON evaluator_protocols(project_id, version);
CREATE INDEX IF NOT EXISTS idx_preflight_project ON preflight_runs(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_import_project ON import_jobs(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_import_spec_project ON import_spec_jobs(project_id, version);
CREATE INDEX IF NOT EXISTS idx_import_spec_state ON import_spec_jobs(state, updated_at);
"""

SCHEMA_VERSION = 4


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


_local = threading.local()


def get_conn() -> sqlite3.Connection:
    path = get_settings().db_path
    conn = getattr(_local, "conn", None)
    if conn is None or getattr(_local, "path", None) != str(path):
        conn = _connect(path)
        _local.conn = conn
        _local.path = str(path)
    return conn


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    conn = get_conn()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def query(sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
    cur = get_conn().execute(sql, tuple(params))
    return [dict(r) for r in cur.fetchall()]


def query_one(sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
    cur = get_conn().execute(sql, tuple(params))
    row = cur.fetchone()
    return dict(row) if row else None


def execute(sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
    return get_conn().execute(sql, tuple(params))


def json_load(value: Any, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def init_db(seed_demo: bool = True) -> None:
    settings = get_settings()
    settings.ensure_dirs()
    conn = get_conn()
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
    providers = [
        ("workbuddy", "WorkBuddy"),
        ("qwen_work", "千问工作"),
        ("doubao_work", "豆包工作"),
    ]
    with tx() as c:
        for provider, display in providers:
            c.execute(
                "INSERT OR IGNORE INTO harness_workers(id,provider,display_name,mode,state,updated_at) VALUES(?,?,?,?,?,?)",
                (f"hw_{provider}", provider, display, "discover", "unknown", now_iso()),
            )
        demo = c.execute("SELECT COUNT(*) AS n FROM projects").fetchone()["n"]
        if seed_demo and demo == 0:
            _seed_demo(c)
    _backfill_branch(conn)


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def _migrate(conn: sqlite3.Connection) -> None:
    """Idempotent migrations for databases created by earlier builds."""
    _ensure_column(conn, "projects", "final_json", "TEXT NOT NULL DEFAULT '{}'")
    _ensure_column(conn, "projects", "control", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "projects", "worker_note", "TEXT")
    _ensure_column(conn, "projects", "archived", "INTEGER NOT NULL DEFAULT 0")
    _ensure_column(conn, "branches", "best_config_json", "TEXT NOT NULL DEFAULT '{}'")
    # Research Project Builder V2 (schema 3). Legacy rows stay readable and keep
    # creation_mode='legacy' so the original start path is unchanged.
    _ensure_column(conn, "projects", "research_type", "TEXT NOT NULL DEFAULT 'algorithm_optimization'")
    _ensure_column(conn, "projects", "creation_mode", "TEXT NOT NULL DEFAULT 'legacy'")
    _ensure_column(conn, "projects", "protocol_json", "TEXT NOT NULL DEFAULT '{}'")
    _ensure_column(conn, "projects", "resources_json", "TEXT NOT NULL DEFAULT '{}'")
    _ensure_column(conn, "projects", "preflight_json", "TEXT NOT NULL DEFAULT '{}'")
    _ensure_column(conn, "projects", "builder_json", "TEXT NOT NULL DEFAULT '{}'")
    _ensure_column(conn, "projects", "protocol_version", "INTEGER NOT NULL DEFAULT 0")
    _ensure_column(conn, "projects", "protocol_frozen_at", "TEXT")
    _ensure_column(conn, "projects", "protocol_hash", "TEXT")
    _ensure_column(conn, "projects", "workspace_ref", "TEXT")


def _seed_demo(c: sqlite3.Connection) -> None:
    """Create the deterministic CPU demo project. It computes real metrics; no mock data."""
    project_id = "prj_demo_cpu"
    branch_id = "br_demo_primary"
    now = now_iso()
    config = {
        "demo": "rule_router",
        "workspace": "projects/example_cpu",
        "baseline": "baseline_weighted_rules_v0",
        "program": "program.md",
        "evaluation": {
            "profile": "fixed_rule_router_evaluator_v1",
            "primary_metric": "macro_f1",
            "direction": "maximize",
            "minimum_improvement": 0.01,
            "protect_evaluator": True,
            "protect_holdout": True,
            "constraints": {"max_latency_ms": 5.0},
        },
        "strategy": {"name": "coordinate_search", "exploration_ratio": 0.3, "max_candidates": 14},
        "dataset": {
            "name": "synthetic_support_router",
            "version": "v1",
            "seed": 20261206,
            "sha256": "generated-deterministically-at-runtime",
        },
    }
    budget = {
        "max_experiments": 12,
        "max_agent_tasks": 0,
        "max_runtime_hours": 1,
        "max_tokens": None,
        "max_additional_paid_cost": 0,
    }
    routing = {"mode": "programmatic", "providers": []}
    c.execute(
        """INSERT INTO projects(id,name,description,state,phase,goal_json,config_json,budget_json,routing_json,
           baseline_json,current_branch_id,created_by,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            project_id,
            "确定性规则路由器",
            "CPU 确定性研究示例：在固定合成数据集上优化规则路由器的权重与特征，真实计算 macro-F1、延迟与约束。",
            "READY",
            "validated",
            json_dump(
                {
                    "objective": "在固定数据划分上提升支持工单路由的 macro-F1，同时保持平均推理延迟低于 5ms。",
                    "non_goals": ["不调用任何外部模型", "不做深度学习训练"],
                    "primary_metric": "macro_f1",
                    "success_criteria": "dev macro-F1 相对基线提升 ≥ 0.01，且 3 个 bootstrap 种子方向一致",
                    "allowed_changes": ["规则权重", "关键词特征", "归一化与 tie-break 参数"],
                    "data_sources": ["deterministic synthetic dataset v1"],
                    "stop_conditions": ["预算耗尽", "连续 4 轮无改进", "用户停止"],
                }
            ),
            json_dump(config),
            json_dump(budget),
            json_dump(routing),
            json_dump({}),
            branch_id,
            "system",
            now,
            now,
        ),
    )
    c.execute(
        "INSERT INTO branches(id,project_id,name,state,is_primary,workspace_ref,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
        (branch_id, project_id, "primary", "active", 1, "projects/example_cpu", now, now),
    )
    c.execute(
        "INSERT INTO research_memory(id,project_id,kind,title,content,refs_json,confidence,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            "mem_demo_scope",
            project_id,
            "semantic",
            "Demo scope",
            "该示例使用确定性合成数据与固定评估器，指标可复现；它不是模型能力评测，结论只适用于当前规则路由器与数据版本。",
            "[]",
            1.0,
            "verified",
            now,
            now,
        ),
    )
    c.execute(
        "INSERT INTO events(event_id,ts,project_id,type,severity,payload_json) VALUES(?,?,?,?,?,?)",
        (
            new_id("evt"),
            now,
            project_id,
            "PROJECT_CREATED",
            "info",
            json_dump({"name": "确定性规则路由器", "seeded": True}),
        ),
    )


def _backfill_branch(conn: sqlite3.Connection) -> None:
    missing = conn.execute(
        "SELECT id FROM projects WHERE current_branch_id IS NULL OR current_branch_id=''"
    ).fetchall()
    for row in missing:
        pid = row["id"]
        bid = new_id("br")
        now = now_iso()
        conn.execute(
            "INSERT INTO branches(id,project_id,name,state,is_primary,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            (bid, pid, "primary", "active", 1, now, now),
        )
        conn.execute("UPDATE projects SET current_branch_id=? WHERE id=?", (bid, pid))


def set_meta(key: str, value: str) -> None:
    execute(
        "INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def get_meta(key: str, default: str | None = None) -> str | None:
    row = query_one("SELECT value FROM meta WHERE key=?", (key,))
    return row["value"] if row else default



