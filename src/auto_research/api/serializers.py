from __future__ import annotations

from typing import Any

import psutil
from fastapi import HTTPException, Request

from ..config import get_settings, now_iso
from ..db import json_load, query, query_one
from ..security import resolve_session


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def current_auth(request: Request) -> dict[str, Any]:
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie)
    session = resolve_session(token)
    if not session:
        raise HTTPException(status_code=401, detail="authentication required")
    return {
        "session_id": session["session_id"],
        "user_id": session["user_id"],
        "username": session["username"],
        "role": session["role"],
        "csrf": session["csrf_token"],
    }


async def admin_auth(request: Request) -> dict[str, Any]:
    user = await current_auth(request)
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="admin role required")
    return user


async def csrf_protect(request: Request, user: dict[str, Any] | None = None) -> None:
    settings = get_settings()
    if user is None:
        user = await current_auth(request)
    supplied = request.headers.get(settings.csrf_header, "")
    if not supplied or supplied != user["csrf"]:
        raise HTTPException(status_code=403, detail="CSRF token missing or invalid")


async def worker_auth(request: Request) -> dict[str, Any]:
    from ..security import verify_api_token

    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else None
    ident = verify_api_token(token)
    if not ident:
        raise HTTPException(status_code=401, detail="worker token required")
    return ident


def project_or_404(pid: str) -> dict[str, Any]:
    p = query_one("SELECT * FROM projects WHERE id=?", (pid,))
    if not p:
        raise HTTPException(status_code=404, detail="project not found")
    return p


def project_summary(p: dict[str, Any]) -> dict[str, Any]:
    pid = p["id"]
    counts = query_one(
        """SELECT
             (SELECT COUNT(*) FROM hypotheses WHERE project_id=?) AS hypotheses,
             (SELECT COUNT(*) FROM experiment_plans WHERE project_id=? AND status!='final_verification') AS experiments,
             (SELECT COUNT(*) FROM decisions WHERE project_id=? AND decision IN ('accept','accept_provisional')) AS accepted,
             (SELECT COUNT(*) FROM findings WHERE project_id=?) AS findings,
             (SELECT COUNT(*) FROM agent_tasks WHERE project_id=? AND state IN ('QUEUED','WAITING_FOR_HARNESS','CLAIMED','RUNNING')) AS open_tasks""",
        (pid, pid, pid, pid, pid),
    )
    baseline = json_load(p.get("baseline_json"), {})
    final = json_load(p.get("final_json"), {})
    goal = json_load(p.get("goal_json"), {})
    last_event = query_one("SELECT ts FROM events WHERE project_id=? ORDER BY seq DESC LIMIT 1", (pid,))
    return {
        "id": pid,
        "name": p["name"],
        "description": p["description"],
"state": p["state"],
        "phase": p["phase"],
        "research_type": p.get("research_type") or "algorithm_optimization",
        "creation_mode": p.get("creation_mode") or "legacy",
        "protocol_frozen": bool(p.get("protocol_frozen_at")),
        "protocol_version": p.get("protocol_version") or 0,
        "preflight_passed": bool((json_load(p.get("preflight_json"), {}) or {}).get("passed")),
        "goal": goal.get("objective", ""),
        "primary_metric": goal.get("primary_metric", (json_load(p.get("config_json"), {}).get("evaluation") or {}).get("primary_metric")),
    "direction": goal.get("direction") or (json_load(p.get("config_json"), {}).get("evaluation") or {}).get("direction") or "maximize",
        "best_score": p["best_score"],
        "verified_score": p["verified_score"],
        "baseline_score": baseline.get("score"),
        "counts": counts,
        "holdout_verified": bool((final.get("holdout") or {}).get("verified")),
        "created_at": p["created_at"],
        "updated_at": p["updated_at"],
        "last_event_at": last_event["ts"] if last_event else p["updated_at"],
"error": p.get("error"),
        "control": p.get("control"),
        "archived": bool(p.get("archived")),
    }


def experiment_row(pid: str) -> list[dict[str, Any]]:
    rows = query(
        """SELECT pl.*, r.id AS run_id, r.state AS run_state, r.commit_ref, r.duration_s AS run_duration_s,
                  r.started_at AS run_started_at, r.finished_at AS run_finished_at,
                  res.id AS result_id, res.baseline_score, res.candidate_score, res.improvement,
                  res.statistical_confidence, res.evaluation_valid, res.constraints_satisfied,
                  d.decision, d.reason, h.title AS hypothesis_title
           FROM experiment_plans pl
           LEFT JOIN experiment_runs r ON r.experiment_id=pl.id
           LEFT JOIN experiment_results res ON res.run_id=r.id
           LEFT JOIN decisions d ON d.experiment_id=pl.id
           LEFT JOIN hypotheses h ON h.id=pl.hypothesis_id
           WHERE pl.project_id=? AND pl.status!='final_verification' ORDER BY pl.created_at DESC""",
        (pid,),
    )
    for r in rows:
        r["control"] = json_load(r.pop("control_json"), {})
        r["treatment"] = json_load(r.pop("treatment_json"), {})
        r["variables"] = json_load(r.pop("variables_json"), {})
        r["metrics"] = json_load(r.pop("metrics_json"), {})
        r["seeds"] = json_load(r.pop("seeds_json"), [])
        r["budget"] = json_load(r.pop("budget_json"), {})
        r["allowed_paths"] = json_load(r.pop("allowed_paths_json"), [])
    return rows


def build_graph(pid: str) -> dict[str, Any]:
    p = project_or_404(pid)
    goal = json_load(p["goal_json"], {})
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def node(nid: str, ntype: str, label: str, meta: dict[str, Any] | None = None) -> None:
        nodes.append({"id": nid, "type": ntype, "label": label[:160], "meta": meta or {}})

    node(f"goal_{pid}", "goal", goal.get("objective", p["name"]), {"metric": goal.get("primary_metric")})
    hypotheses = query("SELECT * FROM hypotheses WHERE project_id=? ORDER BY created_at ASC LIMIT 200", (pid,))
    plans = query(
        """SELECT pl.id, pl.name, pl.hypothesis_id, pl.status, res.candidate_score, res.baseline_score, res.improvement, d.decision
           FROM experiment_plans pl
           LEFT JOIN experiment_runs r ON r.experiment_id=pl.id
           LEFT JOIN experiment_results res ON res.run_id=r.id
           LEFT JOIN decisions d ON d.experiment_id=pl.id
           WHERE pl.project_id=? ORDER BY pl.created_at ASC LIMIT 200""",
        (pid,),
    )
    findings = query("SELECT * FROM findings WHERE project_id=? ORDER BY created_at ASC LIMIT 100", (pid,))
    for h in hypotheses:
        node(h["id"], "hypothesis", h["title"], {"status": h["status"], "origin": h["origin"], "priority": h["priority"]})
        edges.append({"id": f"e_{h['id']}", "source": f"goal_{pid}", "target": h["id"], "type": "derived_from"})
    for x in plans:
        node(x["id"], "experiment", x["name"], {
            "status": x["status"], "decision": x.get("decision"),
            "score": x.get("candidate_score"), "improvement": x.get("improvement"),
        })
        if x.get("hypothesis_id"):
            edges.append({"id": f"e_{x['id']}", "source": x["hypothesis_id"], "target": x["id"], "type": "tests"})
    prev = None
    for x in plans:
        if prev:
            edges.append({"id": f"e_seq_{prev}_{x['id']}", "source": prev, "target": x["id"], "type": "derived_from"})
        prev = x["id"]
    for f in findings:
        node(f["id"], "finding", f["title"], {"status": f["status"], "confidence": f["confidence"]})
        if f.get("experiment_id"):
            edges.append({"id": f"e_{f['id']}", "source": f["experiment_id"], "target": f["id"],
                          "type": "supports" if f["status"] in {"verified", "provisional"} else "refutes"})
    return {"nodes": nodes, "edges": edges}


def overview() -> dict[str, Any]:
    from .. import budget, resources

    projects = query("SELECT * FROM projects ORDER BY updated_at DESC")
    summaries = [project_summary(p) for p in projects]
    state_counts: dict[str, int] = {}
    for s in summaries:
        state_counts[s["state"]] = state_counts.get(s["state"], 0) + 1
    active = next((s for s in summaries if s["state"] not in {"COMPLETED", "STOPPED", "FAILED", "DRAFT", "READY"}), None) or (summaries[0] if summaries else None)
    experiments = query_one(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN d.decision IN ('accept','accept_provisional') THEN 1 ELSE 0 END) AS accepted
           FROM experiment_plans pl LEFT JOIN decisions d ON d.experiment_id=pl.id
           WHERE pl.status NOT IN ('final_verification')"""
    )
    tasks = query(
        "SELECT state, COUNT(*) AS n FROM agent_tasks GROUP BY state"
    )
    usage = query_one(
        "SELECT COALESCE(SUM(input_tokens),0) AS it, COALESCE(SUM(output_tokens),0) AS ot, COUNT(*) AS calls FROM usage"
    )
    pending = query_one("SELECT COUNT(*) AS n FROM approvals WHERE state='pending'")["n"]
    latest_findings = query(
        """SELECT f.*, p.name AS project_name FROM findings f JOIN projects p ON p.id=f.project_id
           ORDER BY f.created_at DESC LIMIT 6"""
    )
    for f in latest_findings:
        f["evidence_refs"] = json_load(f.pop("evidence_refs_json"), [])
    harness = query("SELECT provider,display_name,state,version,process_running,capabilities_json,last_seen_at FROM harness_workers")
    for h in harness:
        h["capabilities"] = json_load(h.pop("capabilities_json"), {})
    gpu = resources.gpu_sample()
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(str(get_settings().data_dir.anchor or "C:\\"))
    exp_series = query(
        """SELECT pl.created_at AS ts, pl.name, res.baseline_score, res.candidate_score, res.improvement, d.decision,
                  pl.project_id
           FROM experiment_plans pl
           LEFT JOIN experiment_runs r ON r.experiment_id=pl.id
           LEFT JOIN experiment_results res ON res.run_id=r.id
           LEFT JOIN decisions d ON d.experiment_id=pl.id
           WHERE pl.status='completed' ORDER BY pl.created_at ASC LIMIT 200"""
)
    best_series = []
    best = None
    direction = str((active or {}).get("direction") or "maximize")
    for e in exp_series:
        if e.get("candidate_score") is not None:
            if direction == "minimize":
                best = min(best if best is not None else float("inf"), e["candidate_score"])
            else:
                best = max(best or 0, e["candidate_score"])
            best_series.append({"ts": e["ts"], "best": round(best, 4), "score": e["candidate_score"]})
    tasks_by_state = {t["state"]: t["n"] for t in tasks}
    return {
        "projects": {"total": len(summaries), "states": state_counts, "active": active},
        "summaries": summaries,
        "experiments": {"total": experiments["total"] or 0, "accepted": experiments["accepted"] or 0},
        "tasks": {"by_state": tasks_by_state, "open": sum(v for k, v in tasks_by_state.items() if k in {"QUEUED", "WAITING_FOR_HARNESS", "CLAIMED", "RUNNING"})},
        "usage": {"input_tokens": usage["it"], "output_tokens": usage["ot"], "calls": usage["calls"], "observed": bool(usage["it"] or usage["ot"])},
        "approvals_pending": pending,
        "findings": latest_findings,
        "harness": harness,
        "resources": {
            "cpu_pct": psutil.cpu_percent(interval=None),
            "ram_pct": vm.percent,
            "ram_used_mb": round(vm.used / 1024 / 1024, 1),
            "ram_total_mb": round(vm.total / 1024 / 1024, 1),
            "disk_free_gb": round(disk.free / 1024 / 1024 / 1024, 2),
            "gpu": gpu,
        },
        "series": {"experiments": list(reversed(exp_series)), "best": best_series, "resources": resources.series(120)},
        "generated_at": now_iso(),
    }



