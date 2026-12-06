import json
import time

from auto_research import db
from auto_research.config import new_id, now_iso
from auto_research.research.engine import Engine
from auto_research.research.reporting import generate_report


def _make_project(max_experiments=3):
    pid = new_id("prj")
    bid = new_id("br")
    now = now_iso()
    cfg = {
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
        "strategy": {"name": "coordinate_search", "exploration_ratio": 0.3},
        "dataset": {"name": "synthetic_support_router_v1", "seed": 20261206},
    }
    budget = {"max_experiments": max_experiments, "max_agent_tasks": 0, "max_runtime_hours": 1,
              "max_tokens": None, "max_additional_paid_cost": 0}
    with db.tx() as conn:
        conn.execute(
            """INSERT INTO projects(id,name,description,state,phase,goal_json,config_json,budget_json,routing_json,
               baseline_json,final_json,current_branch_id,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (pid, "Engine Test", "", "BASELINING", "baseline_pending",
             db.json_dump({"objective": "test", "primary_metric": "macro_f1"}), db.json_dump(cfg),
             db.json_dump(budget), "{}", "{}", "{}", bid, now, now),
        )
        conn.execute(
            "INSERT INTO branches(id,project_id,name,state,is_primary,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            (bid, pid, "primary", "active", 1, now, now),
        )
    return pid


def test_engine_end_to_end_cpu_demo():
    pid = _make_project(3)
    engine = Engine(once=True)
    engine.start()
    try:
        for _ in range(20):
            p = db.query_one("SELECT state FROM projects WHERE id=?", (pid,))
            if p["state"] in {"COMPLETED", "STOPPED", "FAILED", "BLOCKED"}:
                break
            engine.tick()
    finally:
        engine.stop()
    p = db.query_one("SELECT * FROM projects WHERE id=?", (pid,))
    assert p["state"] == "COMPLETED", p
    baseline = db.json_load(p["baseline_json"], {})
    assert baseline["score"] > 0
    assert p["best_score"] > baseline["score"]
    assert p["verified_score"] is not None
    final = db.json_load(p["final_json"], {})
    assert final["holdout"]["valid"] is True
    plans = db.query("SELECT * FROM experiment_plans WHERE project_id=?", (pid,))
    assert len([x for x in plans if x["status"] != "final_verification"]) == 3
    decisions = db.query("SELECT decision FROM decisions WHERE project_id=?", (pid,))
    assert any(d["decision"] == "accept_provisional" for d in decisions)
    report = generate_report(pid)["markdown"]
    assert "留出" in report and "限制" in report
    findings = db.query("SELECT * FROM findings WHERE project_id=?", (pid,))
    assert any(f["status"] == "verified" for f in findings)
