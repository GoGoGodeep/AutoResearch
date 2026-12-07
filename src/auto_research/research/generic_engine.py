"""Generic command-project research loop.

This is the engine path for projects that provide their own generator,
baseline and evaluator.  It consumes the execution contracts in
``research.execution`` and never imports rule_router.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .. import budget, db
from ..artifacts import put_json, put_text
from ..config import new_id, now_iso
from ..events import emit, emit_on
from ..state import set_project_state
from .execution.command import CommandEvaluator, CommandHoldoutFinalizer, ConfigGridSource
from .schema import normalize_protocol, normalize_resources


def _hash_config(config: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(config or {}, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:32]


def _protocol(project: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    research_type = project.get("research_type") or "algorithm_optimization"
    protocol = normalize_protocol(db.json_load(project.get("protocol_json"), {}), research_type)
    resources = normalize_resources(db.json_load(project.get("resources_json"), {}), research_type)
    return protocol, resources


def _context(project: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], CommandEvaluator, ConfigGridSource, CommandHoldoutFinalizer]:
    protocol, resources = _protocol(project)
    evaluator = CommandEvaluator(project["id"], protocol, resources)
    source = ConfigGridSource(protocol)
    finalizer = CommandHoldoutFinalizer(evaluator)
    return protocol, resources, evaluator, source, finalizer


def _block(project_id: str, phase: str, reason: str, error: str) -> None:
    with db.tx() as conn:
        set_project_state(conn, project_id, "BLOCKED", phase=phase, reason=reason)
        conn.execute("UPDATE projects SET error=?, updated_at=? WHERE id=?", (error[:4000], now_iso(), project_id))
    emit("SYSTEM_WARNING", project_id=project_id, severity="error", payload={"message": error[:1000]})


def _baseline(engine: Any, p: dict[str, Any]) -> None:
    pid = p["id"]
    protocol, resources, evaluator, _source, _finalizer = _context(p)
    try:
        ev = evaluator.evaluate({}, split="dev", label="baseline", baseline=True)
    except Exception as exc:
        _block(pid, "baseline_failed", "baseline evaluation failed", f"{type(exc).__name__}: {exc}")
        return
    if not ev.ok or ev.score is None:
        _block(
            pid, "baseline_failed", "baseline evaluation failed",
            (ev.stderr or "基线测量失败")[:1000],
        )
        return
    art = put_json(ev.payload, kind="baseline_result", project_id=pid)
    log = put_text(
        (ev.stdout or "") + "\n--- stderr ---\n" + (ev.stderr or ""),
        kind="log", project_id=pid, suffix=".log",
    )
    baseline = {
        "score": ev.score,
        "metrics": ev.metrics,
        "primary_metric": ev.primary_metric,
        "dataset": ev.payload.get("dataset"),
        "evaluator": ev.payload.get("evaluator"),
        "artifact_id": art["id"],
        "log_artifact_id": log["id"],
        "evaluated_at": now_iso(),
    }
    branch = db.query_one("SELECT * FROM branches WHERE id=?", (p["current_branch_id"],))
    with db.tx() as conn:
        conn.execute(
            "UPDATE projects SET baseline_json=?, best_score=?, started_at=COALESCE(started_at,?) WHERE id=?",
            (db.json_dump(baseline), ev.score, now_iso(), pid),
        )
        if branch:
            conn.execute(
                "UPDATE branches SET baseline_score=?, best_score=?, best_config_json=?, updated_at=? WHERE id=?",
                (ev.score, ev.score, "{}", now_iso(), branch["id"]),
            )
        set_project_state(conn, pid, "RUNNING", phase="baseline_measured")
        emit_on(conn, "BASELINE_MEASURED", project_id=pid, payload={
            "score": ev.score, "primary_metric": ev.primary_metric, "n": ev.n,
        })


def _no_progress(project_id: str, window: int) -> int:
    rows = db.query(
        "SELECT decision FROM decisions WHERE project_id=? ORDER BY created_at DESC LIMIT ?",
        (project_id, max(1, window)),
    )
    return sum(1 for row in rows if row.get("decision") in {"reject", "investigate"})


def _begin_finalize(p: dict[str, Any], reason: str) -> None:
    with db.tx() as conn:
        set_project_state(conn, p["id"], "FINALIZING", phase="finalizing", reason=reason)
    emit("SYSTEM_WARNING", project_id=p["id"], severity="info", payload={"message": f"finalizing: {reason}"})


def _cycle(engine: Any, p: dict[str, Any]) -> None:
    pid = p["id"]
    protocol, resources, evaluator, source, _finalizer = _context(p)
    optimization = protocol["research"]["optimization"]
    primary = str(optimization.get("primary_metric") or "")
    direction = str(optimization.get("direction") or "maximize")
    minimum = float(optimization.get("minimum_improvement") or 0.0)
    status = budget.budget_status(p)
    if status["experiments_used"] >= int(status["limits"]["max_experiments"]):
        _begin_finalize(p, "实验预算已耗尽")
        return
    if status["runtime_hours_used"] >= float(status["limits"]["max_runtime_hours"]):
        _begin_finalize(p, "运行时间预算已耗尽")
        return
    window = int(resources.get("no_progress_threshold") or 4)
    if _no_progress(pid, window) >= window:
        _begin_finalize(p, "连续多轮无改进，触发停止条件")
        return
    branch = db.query_one("SELECT * FROM branches WHERE id=?", (p["current_branch_id"],))
    if not branch:
        raise RuntimeError("project has no branch")
    best_config = db.json_load(branch["best_config_json"], {}) or {}
    best_score = float(branch["best_score"] if branch["best_score"] is not None else 0.0)
    plans = db.query(
        "SELECT treatment_json FROM experiment_plans WHERE project_id=? AND status!='final_verification'",
        (pid,),
    )
    used = {_hash_config(db.json_load(plan["treatment_json"], {})) for plan in plans}
    used.add(_hash_config(best_config))
    round_index = db.query_one(
        "SELECT COUNT(*) AS n FROM experiment_plans WHERE project_id=? AND status!='final_verification'",
        (pid,),
    )["n"]
    proposal = source.propose(best_config=best_config, used_configs=used, round_index=int(round_index))
    if proposal is None:
        _begin_finalize(p, "没有未尝试的候选")
        return
    now = now_iso()
    hyp_id = new_id("hyp")
    plan_id = new_id("exp")
    run_id = new_id("run")
    baseline = db.json_load(p["baseline_json"], {}) or {}
    hypothesis = {
        "title": f"配置候选：{proposal.move}",
        "question": f"在固定 dev 划分上，{proposal.move} 能否提升 {primary}？",
        "motivation": proposal.rationale or "按配置网格提出下一个候选。",
        "hypothesis": f"应用 {proposal.move} 后，{primary} 将优于当前最优 {best_score:.4f}。",
        "evidence": [baseline.get("artifact_id"), {"dataset": baseline.get("dataset")}],
        "method": "单变量/组合配置搜索；固定数据与评估器；候选不改评估器。",
        "expected_improvement": minimum,
        "evaluation_method": f"{evaluator.evaluator.get('kind')} / dev / deterministic",
        "estimated_cost": {"experiments": 1},
        "risk": "dev 过拟合；配置组合有限；候选脚本为项目自带可信代码。",
        "falsification_criteria": f"{primary} 提升 < {minimum}，或硬约束失败。",
        "novelty": "incremental",
        "parent_refs": [p["best_experiment_id"]] if p["best_experiment_id"] else [],
    }
    plan = {
        "name": f"实验 {int(round_index) + 1}：{proposal.move}",
        "control": best_config,
        "treatment": proposal.config,
        "variables": {"independent": proposal.move, "controlled": ["dataset", "split", "evaluator"]},
        "metrics": {"primary": primary, "secondary": [], "direction": direction},
        "success_threshold": minimum,
    }
    with db.tx() as conn:
        conn.execute(
            """INSERT INTO hypotheses(id,project_id,branch_id,title,question,motivation,hypothesis,evidence_json,method,
               expected_improvement,evaluation_method,estimated_cost_json,risk,falsification_criteria,novelty,parent_refs_json,
               status,priority,origin,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                hyp_id, pid, branch["id"], hypothesis["title"], hypothesis["question"], hypothesis["motivation"],
                hypothesis["hypothesis"], db.json_dump(hypothesis["evidence"]), hypothesis["method"],
                hypothesis["expected_improvement"], hypothesis["evaluation_method"],
                db.json_dump(hypothesis["estimated_cost"]), hypothesis["risk"], hypothesis["falsification_criteria"],
                hypothesis["novelty"], db.json_dump(hypothesis["parent_refs"]), "testing", 0.5,
                "programmatic_strategy", now, now,
            ),
        )
        conn.execute(
            """INSERT INTO experiment_plans(id,project_id,hypothesis_id,branch_id,name,control_json,treatment_json,
               variables_json,metrics_json,success_threshold,seeds_json,budget_json,stop_conditions,reproduce_cmd,
               allowed_paths_json,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                plan_id, pid, hyp_id, branch["id"], plan["name"], db.json_dump(best_config),
                db.json_dump(proposal.config), db.json_dump(plan["variables"]),
                db.json_dump(plan["metrics"]), plan["success_threshold"], "[]",
                db.json_dump({"experiments": 1, "timeout_seconds": evaluator.timeout}),
                "budget exhausted; timeout; evaluator invalid",
                "autoresearch reproduce --run " + run_id, db.json_dump([]), "planned", now,
            ),
        )
        budget.reserve(conn, p, "experiment", experiment_id=plan_id)
        conn.execute(
            """INSERT INTO experiment_runs(id,project_id,experiment_id,attempt,state,config_json,seed,command,
               workspace,started_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, pid, plan_id, 1, "running", db.json_dump(proposal.config), None,
             "generic_command", str(evaluator.workspace), now, now),
        )
        set_project_state(conn, pid, "PLANNING", phase="candidate_selected")
        set_project_state(conn, pid, "IMPLEMENTING", phase="candidate_ready")
        set_project_state(conn, pid, "EXECUTING", phase="running_experiment")
        emit_on(conn, "HYPOTHESIS_GENERATED", project_id=pid, payload={"hypothesis_id": hyp_id, "title": hypothesis["title"]})
        emit_on(conn, "EXPERIMENT_PLANNED", project_id=pid, payload={"experiment_id": plan_id, "move": proposal.move})
        emit_on(conn, "EXPERIMENT_STARTED", project_id=pid, payload={
            "experiment_id": plan_id, "run_id": run_id, "control_score": best_score,
        })

    ev = evaluator.evaluate(proposal.config, split="dev", label=plan_id)
    _record_experiment(
        p, branch, hyp_id, plan_id, run_id, proposal, ev, plan, best_score,
        baseline_score=float(baseline.get("score") or 0.0),
        primary=primary, direction=direction, minimum=minimum,
        constraints=protocol["research"]["evaluation"].get("constraints") or [],
    )


def _constraints_ok(metrics: dict[str, Any], constraints: list[dict[str, Any]]) -> tuple[bool, list[dict[str, Any]]]:
    checks = []
    for item in constraints:
        if not isinstance(item, dict):
            continue
        metric = str(item.get("metric") or "")
        op = str(item.get("op") or "<=")
        target = item.get("value")
        value = metrics.get(metric)
        ok = False
        if value is not None and target is not None:
            try:
                left, right = float(value), float(target)
                ok = {
                    "<=": left <= right, ">=": left >= right, "<": left < right,
                    ">": left > right, "==": abs(left - right) < 1e-9,
                }.get(op, False)
            except (TypeError, ValueError):
                ok = False
        checks.append({"metric": metric, "op": op, "value": target, "observed": value, "ok": ok})
    return all(item["ok"] for item in checks), checks


def _record_experiment(
    p: dict[str, Any], branch: dict[str, Any], hyp_id: str, plan_id: str, run_id: str,
    proposal: Any, ev: Any, plan: dict[str, Any], best_score: float,
    *, baseline_score: float, primary: str, direction: str, minimum: float,
    constraints: list[dict[str, Any]],
) -> None:
    pid = p["id"]
    now = now_iso()
    candidate_score = float(ev.score or 0.0)
    improvement = candidate_score - baseline_score if direction == "maximize" else baseline_score - candidate_score
    better = candidate_score > best_score if direction == "maximize" else candidate_score < best_score
    constraints_satisfied, checks = _constraints_ok(ev.metrics, constraints)
    evaluation_valid = bool(ev.ok and ev.score is not None)
    p_value = ev.metrics.get("p_improved", ev.metrics.get("p_value"))
    confidence = float(p_value) if isinstance(p_value, (int, float)) else None
    if not evaluation_valid:
        decision = "retry"
        reason = "评估无效：" + (ev.stderr or "generic evaluation failed")[:300]
    elif improvement >= minimum and better and constraints_satisfied:
        decision = "accept_provisional"
        reason = (
            f"dev {primary} {baseline_score:.4f} -> {candidate_score:.4f} "
            f"（Δ={improvement:+.4f}），达到最小改进 {minimum}；尚未做 holdout 最终验证。"
        )
    elif improvement > 0 and better:
        decision = "investigate"
        reason = f"有正向信号（Δ={improvement:+.4f}），但未达到门槛 {minimum} 或约束未满足。"
    else:
        decision = "reject"
        reason = f"未超过当前最优 {best_score:.4f} 或相对基线改进不足（Δ={improvement:+.4f}）。"
    result_payload = {
        "dev": ev.metrics,
        "evaluation": ev.payload,
        "primary_metric": primary,
        "direction": direction,
        "statistical_method": "none" if confidence is None else "reported p-value",
    }
    eval_art = put_json(ev.payload, kind="evaluation", project_id=pid, experiment_id=plan_id) if ev.payload else None
    log_art = put_text(
        (ev.stdout or "") + "\n--- stderr ---\n" + (ev.stderr or ""),
        kind="log", project_id=pid, experiment_id=plan_id, suffix=".log",
    )
    config_art = put_json(proposal.config, kind="candidate_config", project_id=pid, experiment_id=plan_id)
    evidence = [item["id"] for item in (eval_art, log_art, config_art) if item]
    accepts = decision in {"accept_provisional", "accept"}
    with db.tx() as conn:
        conn.execute(
            "UPDATE budget_reservations SET state='settled', settled_at=? WHERE experiment_id=? AND state='reserved'",
            (now, plan_id),
        )
        conn.execute(
            """UPDATE experiment_runs SET state=?, finished_at=?, exit_code=?, duration_s=?, metrics_json=?,
               checks_json=?, stdout_ref=?, stderr_ref=?, error_class=? WHERE id=?""",
            (
                "completed" if evaluation_valid else "failed", now, ev.exit_code,
                ev.duration_s, db.json_dump(result_payload),
                db.json_dump({"constraints_satisfied": constraints_satisfied, "checks": checks}),
                log_art["id"], log_art["id"], None if evaluation_valid else "evaluation_invalid", run_id,
            ),
        )
        conn.execute("UPDATE experiment_plans SET status=? WHERE id=?", ("completed" if evaluation_valid else "failed", plan_id))
        result_id = new_id("res")
        conn.execute(
            """INSERT INTO experiment_results(id,project_id,run_id,experiment_id,baseline_score,candidate_score,improvement,
               evaluation_valid,constraints_satisfied,statistical_confidence,metrics_json,checks_json,limitations_json,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                result_id, pid, run_id, plan_id, baseline_score, candidate_score, improvement,
                1 if evaluation_valid else 0, 1 if constraints_satisfied else 0, confidence,
                db.json_dump(result_payload), db.json_dump({"checks": checks}),
                db.json_dump([
                    "dev split only; holdout pending final freeze",
                    "custom evaluator: no paired bootstrap unless reported by the evaluator",
                ]), now,
            ),
        )
        conn.execute(
            "INSERT INTO decisions(id,project_id,experiment_id,result_id,decision,reason,evidence_refs_json,decided_by,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (new_id("dec"), pid, plan_id, result_id, decision, reason, db.json_dump(evidence), "decision_engine", now),
        )
        conn.execute("UPDATE hypotheses SET status=?, updated_at=? WHERE id=?",
                     ("supported" if accepts else "refuted", now, hyp_id))
        if accepts:
            conn.execute(
                "UPDATE branches SET best_score=?, best_config_json=?, updated_at=? WHERE id=?",
                (candidate_score, db.json_dump(proposal.config), now, branch["id"]),
            )
            conn.execute(
                "UPDATE projects SET best_experiment_id=?, best_score=?, updated_at=? WHERE id=?",
                (plan_id, candidate_score, now, pid),
            )
            finding_id = new_id("fnd")
            statement = f"{proposal.move} 将 dev {primary} 提升至 {candidate_score:.4f}（基线 {baseline_score:.4f}）。"
            conn.execute(
                "INSERT INTO findings(id,project_id,branch_id,experiment_id,title,statement,kind,confidence,evidence_refs_json,status,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (finding_id, pid, branch["id"], plan_id, f"{proposal.move} 的 dev 结果", statement,
                 "empirical", confidence or 0.0, db.json_dump(evidence), "provisional", now),
            )
            conn.execute(
                "INSERT INTO research_memory(id,project_id,kind,title,content,refs_json,confidence,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (new_id("mem"), pid, "semantic", f"Accepted config {proposal.move}", reason,
                 db.json_dump(evidence), confidence or 0.0, "provisional", now, now),
            )
            emit_on(conn, "FINDING_DISCOVERED", project_id=pid, payload={"finding_id": finding_id, "statement": statement})
        else:
            conn.execute(
                "INSERT INTO research_memory(id,project_id,kind,title,content,refs_json,confidence,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (new_id("mem"), pid, "failure", f"Rejected config {proposal.move}", reason,
                 db.json_dump(evidence), confidence or 0.0, "verified", now, now),
            )
        state = conn.execute("SELECT state FROM projects WHERE id=?", (pid,)).fetchone()["state"]
        if state == "EXECUTING":
            set_project_state(conn, pid, "EVALUATING", phase="evaluation_complete")
            set_project_state(conn, pid, "VERIFYING", phase="deterministic_check")
            set_project_state(conn, pid, "DECIDING", phase="decision_recorded")
            set_project_state(conn, pid, "RECORDING", phase="memory_updated")
            set_project_state(conn, pid, "RUNNING", phase="experiment_cycle")
        emit_on(conn, "EXPERIMENT_COMPLETED", project_id=pid, payload={
            "experiment_id": plan_id, "decision": decision, "improvement": improvement,
            "baseline": baseline_score, "candidate": candidate_score,
        })
        emit_on(conn, "EXPERIMENT_ACCEPTED" if accepts else "EXPERIMENT_REJECTED", project_id=pid, payload={
            "experiment_id": plan_id, "reason": reason,
        })


def _finalize(engine: Any, p: dict[str, Any]) -> None:
    pid = p["id"]
    protocol, resources, evaluator, _source, finalizer = _context(p)
    optimization = protocol["research"]["optimization"]
    primary = str(optimization.get("primary_metric") or "")
    direction = str(optimization.get("direction") or "maximize")
    minimum = float(optimization.get("minimum_improvement") or 0.0)
    branch = db.query_one("SELECT * FROM branches WHERE id=?", (p["current_branch_id"],))
    best_config = db.json_load(branch["best_config_json"], {}) if branch else {}
    baseline = db.json_load(p["baseline_json"], {}) or {}
    baseline_score = float(baseline.get("score") or 0.0)
    plan_id = new_id("exp")
    run_id = new_id("run")
    now = now_iso()
    with db.tx() as conn:
        conn.execute(
            """INSERT INTO experiment_plans(id,project_id,hypothesis_id,branch_id,name,control_json,treatment_json,
               variables_json,metrics_json,success_threshold,seeds_json,budget_json,stop_conditions,reproduce_cmd,
               allowed_paths_json,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                plan_id, pid, None, branch["id"] if branch else "", "Holdout 最终验证",
                "{}", db.json_dump(best_config), db.json_dump({"independent": "frozen best configuration"}),
                db.json_dump({"primary": primary, "split": "holdout"}), minimum, "[]",
                db.json_dump({"experiments": 0, "holdout_evaluations": 1}),
                "single holdout evaluation; no retuning", "autoresearch reproduce --run " + run_id,
                db.json_dump([]), "final_verification", now,
            ),
        )
        conn.execute(
            """INSERT INTO experiment_runs(id,project_id,experiment_id,attempt,state,config_json,seed,command,
               workspace,started_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, pid, plan_id, 1, "running", db.json_dump(best_config), None,
             "generic_holdout", str(evaluator.workspace), now, now),
        )
    final = finalizer.finalize(
        baseline_config={}, best_config=best_config, baseline_score=baseline_score,
        direction=direction, minimum_improvement=minimum,
    )
    valid = bool(final.get("valid"))
    verified = bool(final.get("verified"))
    art = put_json(final, kind="holdout_result", project_id=pid)
    log = put_text(json.dumps(final, ensure_ascii=False, indent=2),
                   kind="log", project_id=pid, experiment_id=plan_id, suffix=".log")
    final_payload = {
        "holdout": final,
        "best_experiment_id": p["best_experiment_id"],
        "best_dev_score": p["best_score"],
        "primary_metric": primary,
        "direction": direction,
        "finalized_at": now,
        "reason": "holdout evaluated once after search freeze",
        "statistical_method": final.get("statistical_method"),
        "artifact_id": art["id"],
    }
    with db.tx() as conn:
        conn.execute(
            """UPDATE experiment_runs SET state=?, finished_at=?, exit_code=?, duration_s=?, metrics_json=?,
               stdout_ref=?, stderr_ref=? WHERE id=?""",
            ("completed" if valid else "failed", now_iso(), None, None,
             db.json_dump(final), log["id"], log["id"], run_id),
        )
        conn.execute("UPDATE experiment_plans SET status='final_verification' WHERE id=?", (plan_id,))
        conn.execute(
            "UPDATE projects SET final_json=?, verified_score=?, updated_at=? WHERE id=?",
            (db.json_dump(final_payload), final.get("candidate_score"), now_iso(), pid),
        )
        if branch:
            conn.execute("UPDATE branches SET state='frozen', updated_at=? WHERE id=?", (now_iso(), branch["id"]))
        if valid:
            finding_id = new_id("fnd")
            statement = (
                f"Holdout {primary} {final.get('baseline_score')} -> {final.get('candidate_score')} "
                f"（Δ={float(final.get('improvement') or 0):+.4f}）；"
                f"{'达到' if verified else '未达到'}最小改进 {minimum}。"
            )
            conn.execute(
                "INSERT INTO findings(id,project_id,branch_id,experiment_id,title,statement,kind,confidence,evidence_refs_json,status,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (finding_id, pid, branch["id"] if branch else None, plan_id, "Holdout 最终验证", statement,
                 "empirical", 0.0, db.json_dump([art["id"], log["id"]]),
                 "verified" if verified else "provisional", now_iso()),
            )
            conn.execute(
                "INSERT INTO research_memory(id,project_id,kind,title,content,refs_json,confidence,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (new_id("mem"), pid, "semantic", "Final holdout result", statement,
                 db.json_dump([art["id"]]), 0.0, "verified" if verified else "provisional", now_iso(), now_iso()),
            )
            emit_on(conn, "FINDING_DISCOVERED", project_id=pid, payload={
                "finding_id": finding_id, "verified": verified, "statement": statement,
            })
        set_project_state(conn, pid, "COMPLETED", phase="completed")
    try:
        from .reporting import generate_report
        report = generate_report(pid)
        put_text(report["markdown"], kind="report", project_id=pid, suffix=".md")
        db.get_conn().execute(
            "UPDATE projects SET final_json=? WHERE id=?",
            (db.json_dump({**final_payload, "report": report}), pid),
        )
    except Exception as exc:
        emit("SYSTEM_WARNING", project_id=pid, severity="warning",
             payload={"message": "报告生成失败", "error": str(exc)[:300]})


def step_project(engine: Any, project: dict[str, Any]) -> bool:
    """Run one generic-engine step. Returns False when this is not a generic project."""
    cfg = db.json_load(project.get("config_json"), {}) or {}
    if cfg.get("execution_adapter") != "command":
        return False
    state = project["state"]
    if state == "BASELINING":
        _baseline(engine, project)
    elif state in {"RUNNING", "PLANNING", "WAITING_FOR_AGENT"}:
        _cycle(engine, project)
    elif state == "FINALIZING":
        _finalize(engine, project)
    elif state in {"IMPLEMENTING", "EXECUTING", "EVALUATING", "VERIFYING", "DECIDING", "RECORDING"}:
        with db.tx() as conn:
            set_project_state(conn, project["id"], "RUNNING", phase="reconciled", reason="no live run")
    return True