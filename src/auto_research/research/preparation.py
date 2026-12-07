"""Protocol freeze and research preparation.

Preparation is a bounded, one-shot stage: it writes artifacts, measures the
baseline when a trusted built-in baseline exists, runs preflight, and then
either releases the project to READY or blocks it with explicit reasons.
"""
from __future__ import annotations

from typing import Any

from .. import db
from ..config import get_settings, now_iso
from ..events import emit, emit_on
from ..evaluation.rule_router import dataset_fingerprint
from . import documents
from .lifecycle import advance_to
from .preflight import run_preflight
from .rule_router_bridge import run_rule_router_eval
from .schema import (
    normalize_protocol,
    normalize_resources,
    protocol_hash,
    validate_protocol,
)
from .types import type_profile


class ProtocolValidationError(ValueError):
    def __init__(self, validation: dict[str, Any]):
        super().__init__("research protocol is not valid")
        self.validation = validation


class LifecycleError(ValueError):
    pass


def _engine_config(project: dict[str, Any], protocol: dict[str, Any], resources: dict[str, Any]) -> dict[str, Any]:
    research = protocol["research"]
    evaluation = research["evaluation"]
    optimization = research["optimization"]
    evaluator = evaluation.get("evaluator") or {}
    demo = "rule_router" if evaluator.get("kind") == "builtin.rule_router" else "custom"
    constraints = {}
    for c in evaluation.get("constraints") or []:
        if c.get("metric") == "latency_ms":
            constraints["max_latency_ms"] = c.get("value")
    return {
        "demo": demo,
        "execution_adapter": "rule_router" if demo == "rule_router" else "command",
        "workspace": protocol["definition"].get("workspace") or f"runs/workspaces/{project['id']}/repo",
        "baseline": research["baseline"].get("name"),
        "program": "program.md",
        "evaluation": {
            "profile": evaluator.get("profile"),
            "evaluator_kind": evaluator.get("kind"),
            "primary_metric": optimization.get("primary_metric"),
            "direction": optimization.get("direction"),
            "minimum_improvement": optimization.get("minimum_improvement"),
            "improvement_type": optimization.get("improvement_type"),
            "protect_evaluator": bool(evaluator.get("protected", True)),
            "protect_holdout": bool((evaluation.get("holdout") or {}).get("once", True)),
            "constraints": constraints,
            "constraints_list": evaluation.get("constraints") or [],
            "metrics": evaluation.get("metrics") or [],
            "mode": evaluation.get("mode"),
        },
        "strategy": research.get("strategy") or {},
        "dataset": research.get("dataset") or {},
        "research_type": project.get("research_type"),
        "protocol_hash": project.get("protocol_hash"),
    }


def _engine_budget(resources: dict[str, Any]) -> dict[str, Any]:
    return {
        "max_experiments": int(resources.get("experiment_budget", 12)),
        "max_agent_tasks": int(resources.get("task_budget", 40)),
        "max_runtime_hours": float(resources.get("wall_time_hours", 2)),
        "max_tokens": resources.get("token_budget"),
        "max_additional_paid_cost": float(resources.get("paid_cost_budget_usd", 0)),
    }


def _engine_goal(project: dict[str, Any], protocol: dict[str, Any], resources: dict[str, Any]) -> dict[str, Any]:
    definition = protocol["definition"]
    research = protocol["research"]
    optimization = research["optimization"]
    evaluation = research["evaluation"]
    return {
        "objective": "；".join(str(x) for x in (definition.get("objectives") or [])) or definition.get("question"),
        "question": definition.get("question"),
        "background": definition.get("background"),
        "research_type": project.get("research_type"),
        "primary_metric": optimization.get("primary_metric"),
        "direction": optimization.get("direction"),
        "minimum_improvement": optimization.get("minimum_improvement"),
        "success_criteria": (
            f"{optimization.get('primary_metric')} 改进 ≥ {optimization.get('minimum_improvement')} "
            f"({optimization.get('improvement_type')})，并满足硬约束与统计验证"
        ),
        "non_goals": ["不伪造文献、实验数据或 Harness 能力", "不读取 Holdout 标签", "不修改 Evaluator"],
        "allowed_changes": [r.get("name") for r in (research.get("routes") or []) if r.get("name")],
        "data_sources": [research.get("dataset", {}).get("name")],
        "stop_conditions": resources.get("stop_conditions") or [],
        "deliverables": definition.get("deliverables") or [],
        "evaluation_mode": evaluation.get("mode"),
        "metrics": evaluation.get("metrics") or [],
    }


def _ensure_dataset_fingerprint(protocol: dict[str, Any]) -> None:
    dataset = protocol["research"]["dataset"]
    evaluator = protocol["research"]["evaluation"].get("evaluator") or {}
    if evaluator.get("kind") == "builtin.rule_router" and not dataset.get("sha256"):
        dataset["sha256"] = dataset_fingerprint()
    if evaluator.get("kind") == "builtin.rule_router" and not dataset.get("name"):
        dataset["name"] = "synthetic_support_router_v1"
    if evaluator.get("kind") == "builtin.rule_router":
        dataset["kind"] = "builtin"
        dataset.setdefault("split", {"dev": 1200, "holdout": 500})


def freeze_protocol(project: dict[str, Any], *, actor: str | None = None) -> dict[str, Any]:
    pid = project["id"]
    research_type = project.get("research_type") or "algorithm_optimization"
    protocol = normalize_protocol(db.json_load(project.get("protocol_json"), {}), research_type)
    resources = normalize_resources(db.json_load(project.get("resources_json"), {}), research_type)
    _ensure_dataset_fingerprint(protocol)
    validation = validate_protocol(protocol, resources, research_type)
    if not validation["valid"]:
        raise ProtocolValidationError(validation)
    protocol = validation["protocol"]
    resources = validation["resources"]
    h = protocol_hash(protocol, resources)
    version = int(project.get("protocol_version") or 0) + 1
    now = now_iso()
    with db.tx() as conn:
        try:
            advance_to(conn, pid, "REVIEW_REQUIRED", phase="protocol_review", reason="freeze requested")
        except ValueError as exc:
            raise LifecycleError(str(exc)) from exc
        conn.execute(
            """INSERT INTO evaluator_protocols(id,project_id,version,config_json,validation_json,state,hash,created_at,frozen_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            ("evp_" + pid.split("_", 1)[-1] + f"_{version}", pid, version,
             db.json_dump({"protocol": protocol, "resources": resources}),
             db.json_dump({"valid": True, "warnings": validation["warnings"]}),
             "frozen", h, now, now),
        )
        conn.execute(
            """UPDATE projects SET protocol_json=?, resources_json=?, protocol_hash=?, protocol_version=?,
               protocol_frozen_at=?, workspace_ref=?, goal_json=?, config_json=?, budget_json=?, routing_json=?,
               updated_at=? WHERE id=?""",
            (
                db.json_dump(protocol), db.json_dump(resources), h, version, now,
                protocol["definition"].get("workspace") or f"runs/workspaces/{pid}/repo",
                db.json_dump(_engine_goal(project, protocol, resources)),
                db.json_dump(_engine_config(project, protocol, resources)),
                db.json_dump(_engine_budget(resources)),
                db.json_dump({
                    "mode": resources.get("routing_strategy"),
                    "providers": [x.get("provider") for x in resources.get("harnesses", []) if x.get("enabled")],
                }),
                now, pid,
            ),
        )
        advance_to(conn, pid, "PREPARING", phase="protocol_frozen", reason="protocol frozen")
        emit_on(conn, "PROTOCOL_FROZEN", project_id=pid, payload={
            "protocol_hash": h, "version": version, "research_type": research_type,
            "metrics": len(protocol["research"]["evaluation"]["metrics"]),
            "frozen_by": actor,
        })
    refreshed = db.query_one("SELECT * FROM projects WHERE id=?", (pid,))
    documents.write_generated_documents(refreshed, source="protocol_freeze", created_by=actor)
    return {
        "protocol": protocol,
        "resources": resources,
        "protocol_hash": h,
        "protocol_version": version,
        "validation": validation,
    }


def _baseline_preparation(project: dict[str, Any], protocol: dict[str, Any]) -> dict[str, Any]:
    research = protocol["research"]
    baseline = research["baseline"]
    evaluator = research["evaluation"].get("evaluator") or {}
    if evaluator.get("kind") != "builtin.rule_router":
        return {"status": "not_prepared", "reason": "该研究类型没有内置可信 Baseline；预检将依赖协议声明的自检"}
    config = baseline.get("config") if isinstance(baseline.get("config"), dict) and baseline.get("config") else None
    workspace = get_settings().workspaces_dir / project["id"] / "preparation"
    result = run_rule_router_eval(
        workspace / "baseline", split="dev", bootstrap_rounds=60, timeout=120, config=config,
    )
    if not result.get("ok"):
        return {"status": "failed", "reason": (result.get("stderr") or "baseline failed")[-1200:],
                "duration_s": result.get("duration_s")}
    data = result.get("result") or {}
    metrics = data.get("candidate") or {}
    prepared = {
        "status": "measured",
        "score": metrics.get("macro_f1"),
        "accuracy": metrics.get("accuracy"),
        "latency_ms": metrics.get("avg_latency_ms"),
        "per_class": metrics.get("per_class"),
        "confusion": metrics.get("confusion"),
        "dataset": data.get("dataset"),
        "evaluator": data.get("evaluator"),
        "duration_s": result.get("duration_s"),
        "measured_at": now_iso(),
        "split": "dev",
        "note": "准备阶段测量；正式启动时引擎会重新测量受保护 Baseline。",
    }
    with db.tx() as conn:
        conn.execute(
            "UPDATE projects SET baseline_json=?, updated_at=? WHERE id=?",
            (db.json_dump(prepared), now_iso(), project["id"]),
        )
        emit_on(conn, "PREPARATION_BASELINE_MEASURED", project_id=project["id"], payload={
            "score": prepared["score"], "dataset": (data.get("dataset") or {}).get("sha256"),
        })
    return prepared


def prepare_project(project: dict[str, Any], *, actor: str | None = None) -> dict[str, Any]:
    pid = project["id"]
    if not project.get("protocol_frozen_at"):
        raise LifecycleError("协议尚未冻结，不能进入研究准备")
    research_type = project.get("research_type") or "algorithm_optimization"
    protocol = normalize_protocol(db.json_load(project["protocol_json"], {}), research_type)
    resources = normalize_resources(db.json_load(project["resources_json"], {}), research_type)
    state = project.get("state")
    with db.tx() as conn:
        try:
            if state not in {"PREPARING", "VALIDATING", "BLOCKED", "READY"}:
                advance_to(conn, pid, "PREPARING", phase="preparing_artifacts", reason="preparation requested")
            else:
                conn.execute("UPDATE projects SET phase=?, updated_at=? WHERE id=?",
                             ("preparing_artifacts", now_iso(), pid))
        except ValueError as exc:
            raise LifecycleError(str(exc)) from exc
    emit("PREPARATION_STARTED", project_id=pid, payload={"research_type": research_type})
    baseline = _baseline_preparation(project, protocol)
    refreshed = db.query_one("SELECT * FROM projects WHERE id=?", (pid,))
    documents_written = documents.write_generated_documents(refreshed, source="preparation", created_by=actor)
    with db.tx() as conn:
        try:
            advance_to(conn, pid, "VALIDATING", phase="preflight", reason="preparation completed")
        except ValueError as exc:
            raise LifecycleError(str(exc)) from exc
    report = run_preflight(db.query_one("SELECT * FROM projects WHERE id=?", (pid,)), require_frozen=True, actor=actor)
    final_state = "READY" if report["passed"] else "BLOCKED"
    error_text = None
    if not report["passed"]:
        error_text = "；".join(f"{x.get('id')}: {x.get('detail')}" for x in report.get("blocking", []))[:2000]
    with db.tx() as conn:
        from ..state import set_project_state

        set_project_state(
            conn, pid, final_state,
            phase="preflight_passed" if report["passed"] else "preflight_blocked",
            reason="preflight passed" if report["passed"] else "preflight failed",
        )
        conn.execute("UPDATE projects SET error=?, updated_at=? WHERE id=?", (error_text, now_iso(), pid))
        emit_on(conn, "PREPARATION_COMPLETED" if report["passed"] else "PREPARATION_BLOCKED",
                project_id=pid, severity="info" if report["passed"] else "warning",
                payload={"preflight": report["summary"], "baseline": baseline.get("status"),
                         "documents": len(documents_written)})
    return {
        "state": final_state,
        "baseline": baseline,
        "preflight": report,
        "documents": documents.list_documents(pid),
        "protocol_hash": project.get("protocol_hash"),
    }


def refresh_preflight(project: dict[str, Any], *, actor: str | None = None) -> dict[str, Any]:
    """Re-run preflight from READY/BLOCKED without changing the frozen protocol."""
    report = run_preflight(project, require_frozen=True, actor=actor)
    if project.get("protocol_frozen_at"):
        if report["passed"] and project["state"] == "BLOCKED":
            with db.tx() as conn:
                from ..state import set_project_state

                try:
                    set_project_state(conn, project["id"], "READY", phase="preflight_passed", reason="preflight rerun passed")
                except ValueError:
                    pass
                conn.execute("UPDATE projects SET error=NULL, updated_at=? WHERE id=?", (now_iso(), project["id"]))
        elif not report["passed"] and project["state"] == "READY":
            with db.tx() as conn:
                from ..state import set_project_state

                try:
                    set_project_state(conn, project["id"], "BLOCKED", phase="preflight_blocked", reason="preflight rerun failed")
                except ValueError:
                    pass
                conn.execute("UPDATE projects SET error=?, updated_at=? WHERE id=?",
                             ("；".join(f"{x.get('id')}: {x.get('detail')}" for x in report.get("blocking", []))[:2000],
                              now_iso(), project["id"]))
    return report