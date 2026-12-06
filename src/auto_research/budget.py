from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import get_settings, new_id, now_iso
from .db import json_dump, json_load, query, query_one


def _hours_since(iso: str | None) -> float:
    if not iso:
        return 0.0
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 3600)
    except ValueError:
        return 0.0


def merged_budget(project: dict[str, Any]) -> dict[str, Any]:
    defaults = get_settings().budget_defaults or {}
    budget = {
        "max_experiments": int(defaults.get("max_experiments", 20)),
        "max_agent_tasks": int(defaults.get("max_agent_tasks", 100)),
        "max_runtime_hours": float(defaults.get("max_runtime_hours", 4)),
        "max_tokens": defaults.get("max_tokens"),
        "max_additional_paid_cost": float(defaults.get("max_additional_paid_cost", 0)),
    }
    budget.update(json_load(project.get("budget_json"), {}) or {})
    return budget


def budget_status(project: dict[str, Any]) -> dict[str, Any]:
    budget = merged_budget(project)
    experiments = query_one(
        "SELECT COUNT(*) AS n FROM experiment_plans WHERE project_id=? AND status IN ('completed','failed')",
        (project["id"],),
    )["n"]
    tasks = query_one("SELECT COUNT(*) AS n FROM agent_tasks WHERE project_id=?", (project["id"],))["n"]
    reserved = query(
        "SELECT kind, COUNT(*) AS n FROM budget_reservations WHERE project_id=? AND state='reserved' GROUP BY kind",
        (project["id"],),
    )
    reserved_map = {r["kind"]: r["n"] for r in reserved}
    usage = query_one(
        "SELECT COALESCE(SUM(input_tokens),0) AS it, COALESCE(SUM(output_tokens),0) AS ot, "
        "COALESCE(SUM(cost_usd),0) AS cost FROM usage WHERE project_id=?",
        (project["id"],),
    )
    return {
        "limits": budget,
        "experiments_used": experiments,
        "experiments_reserved": reserved_map.get("experiment", 0),
        "agent_tasks_used": tasks,
        "agent_tasks_reserved": reserved_map.get("agent_task", 0),
        "runtime_hours_used": round(_hours_since(project.get("started_at")), 3),
        "tokens_input": usage["it"],
        "tokens_output": usage["ot"],
        "cost_usd": round(usage["cost"] or 0.0, 4),
        "tokens_observed": bool(usage["it"] or usage["ot"]),
    }


def check_budget(project: dict[str, Any], kind: str, amount: int = 1) -> tuple[bool, str]:
    status = budget_status(project)
    limits = status["limits"]
    if kind == "experiment":
        used = status["experiments_used"] + status["experiments_reserved"]
        if used + amount > int(limits["max_experiments"]):
            return False, f"experiment budget exhausted ({used}/{limits['max_experiments']})"
    if kind == "agent_task":
        used = status["agent_tasks_used"] + status["agent_tasks_reserved"]
        if used + amount > int(limits["max_agent_tasks"]):
            return False, f"agent task budget exhausted ({used}/{limits['max_agent_tasks']})"
    if status["runtime_hours_used"] >= float(limits["max_runtime_hours"]):
        return False, f"runtime budget exhausted ({status['runtime_hours_used']}h)"
    return True, ""


def reserve(conn, project: dict[str, Any], kind: str, *, task_id: str | None = None,
            experiment_id: str | None = None) -> str:
    ok, reason = check_budget(project, kind)
    if not ok:
        raise RuntimeError(reason)
    rid = new_id("bud")
    conn.execute(
        "INSERT INTO budget_reservations(id,project_id,kind,amount_json,state,task_id,experiment_id,created_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (rid, project["id"], kind, json_dump({"count": 1}), "reserved", task_id, experiment_id, now_iso()),
    )
    return rid


def settle(reservation_id: str, state: str = "settled") -> None:
    from .db import get_conn

    get_conn().execute(
        "UPDATE budget_reservations SET state=?, settled_at=? WHERE id=?",
        (state, now_iso(), reservation_id),
    )


def record_usage(project_id: str | None, worker_id: str | None, task_id: str | None,
                 input_tokens: int | None, output_tokens: int | None, estimated: bool,
                 source: str, wall_time_s: float | None = None, note: str | None = None) -> None:
    from .db import get_conn

    get_conn().execute(
        "INSERT INTO usage(id,project_id,worker_id,task_id,input_tokens,output_tokens,estimated,cost_usd,wall_time_s,source,note,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (new_id("usg"), project_id, worker_id, task_id, input_tokens, output_tokens, 1 if estimated else 0,
         None, wall_time_s, source, note, now_iso()),
    )
