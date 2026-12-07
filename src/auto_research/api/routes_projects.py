from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import budget, db
from ..artifacts import put_json
from ..config import new_id, now_iso
from ..events import audit, emit
from ..budget import budget_status
from ..events import audit, emit
from ..research.preflight import preflight_gate
from ..research.reporting import generate_report
from ..state import set_project_state
from .deps import admin_auth, client_ip, csrf_protect, current_auth, project_or_404, worker_online
from .serializers import build_graph, experiment_row, project_summary

router = APIRouter(prefix="/api", tags=["projects"])

DEMOS = {"rule_router", "prompt_optimization", "manual"}


class ProjectCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = ""
    goal: dict[str, Any]
    config: dict[str, Any]
    budget: dict[str, Any] = Field(default_factory=dict)
    routing: dict[str, Any] = Field(default_factory=dict)


class ProjectPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    goal: dict[str, Any] | None = None


class ChatBody(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


def _validate_create(body: ProjectCreate) -> dict[str, Any]:
    cfg = dict(body.config or {})
    demo = cfg.get("demo", "manual")
    if demo not in DEMOS:
        raise HTTPException(status_code=400, detail=f"unsupported demo type: {demo}")
    if demo == "rule_router":
        cfg.setdefault("workspace", "projects/example_cpu")
        cfg.setdefault("baseline", "baseline_weighted_rules_v0")
        cfg.setdefault("program", "program.md")
        ev = cfg.setdefault("evaluation", {})
        ev.setdefault("profile", "fixed_rule_router_evaluator_v1")
        ev.setdefault("primary_metric", "macro_f1")
        ev.setdefault("direction", "maximize")
        ev.setdefault("minimum_improvement", 0.01)
        ev.setdefault("protect_evaluator", True)
        ev.setdefault("protect_holdout", True)
        ev.setdefault("constraints", {"max_latency_ms": 5.0})
        cfg.setdefault("dataset", {"name": "synthetic_support_router_v1", "seed": 20261206})
    elif demo in {"prompt_optimization", "manual"}:
        ev = cfg.setdefault("evaluation", {})
        ev.update({
            "profile": "requires_verified_harness",
            "primary_metric": ev.get("primary_metric", "task_success"),
            "direction": "maximize",
            "minimum_improvement": ev.get("minimum_improvement", 0.01),
            "protect_evaluator": True,
            "protect_holdout": True,
        })
    b = {
        "max_experiments": 12,
        "max_agent_tasks": 0,
        "max_runtime_hours": 1,
        "max_tokens": None,
        "max_additional_paid_cost": 0,
    }
    b.update(body.budget or {})
    for key in ("max_experiments", "max_agent_tasks", "max_runtime_hours", "max_additional_paid_cost"):
        try:
            if float(b[key]) < 0:
                raise ValueError
        except (TypeError, ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=f"invalid budget field {key}") from exc
    if int(b["max_experiments"]) > 200 or int(b["max_agent_tasks"]) > 5000:
        raise HTTPException(status_code=400, detail="budget exceeds allowed maximum")
    return {"config": cfg, "budget": b, "goal": body.goal or {}, "routing": body.routing or {}}


@router.get("/projects")
async def list_projects(request: Request, include_archived: bool = False) -> dict[str, Any]:
    await current_auth(request)
    sql = "SELECT * FROM projects"
    if not include_archived:
        sql += " WHERE archived=0"
    sql += " ORDER BY updated_at DESC"
    rows = db.query(sql)
    return {"projects": [project_summary(p) for p in rows]}


@router.post("/projects")
async def create_project(body: ProjectCreate, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    vals = _validate_create(body)
    pid = new_id("prj")
    bid = new_id("br")
    now = now_iso()
    with db.tx() as conn:
        conn.execute(
            """INSERT INTO projects(id,name,description,state,phase,goal_json,config_json,budget_json,routing_json,
               baseline_json,final_json,current_branch_id,created_by,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                pid, body.name.strip(), body.description.strip()[:2000], "DRAFT", "created",
                db.json_dump(vals["goal"]), db.json_dump(vals["config"]), db.json_dump(vals["budget"]),
                db.json_dump(vals["routing"]), "{}", "{}", bid, user["user_id"], now, now,
            ),
        )
        conn.execute(
            "INSERT INTO branches(id,project_id,name,state,is_primary,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            (bid, pid, "primary", "active", 1, now, now),
        )
        from ..events import emit_on

        emit_on(conn, "PROJECT_CREATED", project_id=pid, payload={"name": body.name, "demo": vals["config"].get("demo")})
    audit("project_created", user["user_id"], pid, {"name": body.name}, client_ip(request))
    return {"project": project_summary(project_or_404(pid))}


@router.get("/projects/{pid}")
async def project_detail(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    p = project_or_404(pid)
    branch = db.query_one("SELECT * FROM branches WHERE id=?", (p["current_branch_id"],))
    if branch:
        branch["best_config"] = db.json_load(branch.pop("best_config_json"), {})
    data = {
        **{k: p[k] for k in (
            "id", "name", "description", "state", "phase", "created_at", "updated_at", "started_at",
            "stopped_at", "error", "control", "worker_note", "best_score", "verified_score",
            "best_experiment_id", "archived", "research_type", "creation_mode", "protocol_frozen_at",
            "protocol_hash", "protocol_version", "workspace_ref",
        )},
        "goal": db.json_load(p["goal_json"], {}),
        "config": db.json_load(p["config_json"], {}),
        "budget": db.json_load(p["budget_json"], {}),
        "routing": db.json_load(p["routing_json"], {}),
        "baseline": db.json_load(p["baseline_json"], {}),
        "final": db.json_load(p["final_json"], {}),
        "protocol": db.json_load(p["protocol_json"], {}),
        "resources": db.json_load(p["resources_json"], {}),
        "preflight": db.json_load(p["preflight_json"], {}),
        "builder": db.json_load(p["builder_json"], {}),
        "branch": branch,
        "budget_status": budget.budget_status(p),
        "worker_online": worker_online(),
        "summary": project_summary(p),
        "counts": project_summary(p)["counts"],
        "holdout_verified": project_summary(p)["holdout_verified"],
        "primary_metric": project_summary(p)["primary_metric"],
        "last_event_at": project_summary(p)["last_event_at"],
        "preflight_gate": dict(zip(("ok", "reason"), preflight_gate(p))),
    }
    if data["final"].get("report"):
        data["report_available"] = True
    return {"project": data}


@router.patch("/projects/{pid}")
async def patch_project(pid: str, body: ProjectPatch, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    p = project_or_404(pid)
    if p["state"] in {
        "SCOPING", "DESIGNING", "REVIEW_REQUIRED", "PREPARING", "VALIDATING",
        "BASELINING", "RUNNING", "PLANNING", "EXECUTING", "EVALUATING", "VERIFYING",
        "DECIDING", "RECORDING", "FINALIZING",
    }:
        raise HTTPException(status_code=409, detail="project is active; pause it before editing")
    updates, params = [], []
    if body.name:
        updates.append("name=?")
        params.append(body.name.strip()[:120])
    if body.description is not None:
        updates.append("description=?")
        params.append(body.description.strip()[:2000])
    if body.goal is not None:
        updates.append("goal_json=?")
        params.append(db.json_dump(body.goal))
    if not updates:
        return {"project": project_summary(p)}
    updates.append("updated_at=?")
    params.extend([now_iso(), pid])
    db.get_conn().execute(f"UPDATE projects SET {', '.join(updates)} WHERE id=?", params)
    audit("project_updated", user["user_id"], pid, {}, client_ip(request))
    return {"project": project_summary(project_or_404(pid))}


@router.delete("/projects/{pid}")
async def delete_project(pid: str, request: Request) -> dict[str, Any]:
    """Soft-delete a project into the recycle bin.

    Evidence, experiments and documents are preserved; the row is only marked
    archived so it disappears from the default portfolio and can be restored.
    """
    user = await admin_auth(request)
    await csrf_protect(request, user)
    p = project_or_404(pid)
    if p.get("archived"):
        return {"deleted": True, "recoverable": True, "project": project_summary(p)}
    active = {
        "BASELINING", "RUNNING", "PAUSED", "PAUSING", "RESUMING", "PLANNING",
        "WAITING_FOR_AGENT", "IMPLEMENTING", "EXECUTING", "EVALUATING",
        "VERIFYING", "DECIDING", "RECORDING",
    }
    if p["state"] in active:
        raise HTTPException(
            status_code=409,
            detail="运行中的项目不能直接删除；请先停止或取消研究，再移入回收站",
        )
    now = now_iso()
    with db.tx() as conn:
        conn.execute("UPDATE projects SET archived=1, updated_at=? WHERE id=?", (now, pid))
        from ..events import emit_on

        emit_on(conn, "PROJECT_DELETED", project_id=pid, payload={
            "by": user["username"], "recoverable": True, "mode": "recycle_bin",
        })
    audit("project_delete", user["user_id"], pid, {"recoverable": True}, client_ip(request))
    return {
        "deleted": True,
        "recoverable": True,
        "project": project_summary(project_or_404(pid)),
    }


@router.post("/projects/{pid}/restore")
async def restore_project(pid: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    p = project_or_404(pid)
    if not p.get("archived"):
        return {"restored": False, "project": project_summary(p)}
    now = now_iso()
    with db.tx() as conn:
        conn.execute("UPDATE projects SET archived=0, updated_at=? WHERE id=?", (now, pid))
        from ..events import emit_on

        emit_on(conn, "PROJECT_RESTORED", project_id=pid, payload={"by": user["username"]})
    audit("project_restore", user["user_id"], pid, {}, client_ip(request))
    return {"restored": True, "project": project_summary(project_or_404(pid))}


@router.post("/projects/{pid}/actions/{action}")
async def project_action(pid: str, action: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    p = project_or_404(pid)
    now = now_iso()
    if action == "start":
        if p["state"] not in {"DRAFT", "READY", "BLOCKED"}:
            raise HTTPException(status_code=409, detail=f"cannot start from {p['state']}")
        cfg = db.json_load(p["config_json"], {})
        is_builder_project = (p.get("creation_mode") or "legacy") != "legacy" or bool(p.get("protocol_frozen_at"))
        if is_builder_project:
            ok, reason = preflight_gate(p)
            if not ok:
                raise HTTPException(status_code=409, detail=f"预检未通过，不能启动正式研究：{reason}")
            if p["state"] != "READY":
                raise HTTPException(status_code=409, detail=f"项目尚未就绪（{p['state']}）；请先完成研究准备与预检")
            if cfg.get("demo") != "rule_router" and cfg.get("execution_adapter") != "command":
                raise HTTPException(
                    status_code=409,
                    detail="该协议使用非内置 Evaluator，且没有可用的通用执行器。请配置已验证 Harness 执行器后再启动",
                )
        if cfg.get("demo") != "rule_router" and cfg.get("execution_adapter") != "command":
            raise HTTPException(status_code=409, detail="该项目需要已验证 Harness 或通用执行器；当前无法自动运行")
        bstat = budget.budget_status(p)
        if int(bstat["limits"]["max_experiments"]) < 1:
            raise HTTPException(status_code=400, detail="max_experiments must be >= 1")
        with db.tx() as conn:
            if p["state"] != "READY":
                set_project_state(conn, pid, "READY", phase="validated")
            set_project_state(conn, pid, "BASELINING", phase="baseline_pending")
            conn.execute(
                "UPDATE projects SET started_at=COALESCE(started_at,?), stopped_at=NULL, error=NULL, control='' WHERE id=?",
                (now, pid),
            )
        emit("RESEARCH_STARTED", project_id=pid, payload={"action": "start", "by": user["username"]})
        audit("project_start", user["user_id"], pid, {}, client_ip(request))
    elif action == "pause":
        if p["state"] not in {"BASELINING", "RUNNING", "PLANNING", "WAITING_FOR_AGENT", "IMPLEMENTING", "EXECUTING", "EVALUATING", "VERIFYING", "DECIDING", "RECORDING"}:
            raise HTTPException(status_code=409, detail=f"cannot pause from {p['state']}")
        with db.tx() as conn:
            conn.execute("UPDATE projects SET control='pause', updated_at=? WHERE id=?", (now, pid))
            if not worker_online():
                set_project_state(conn, pid, "PAUSING", phase="pause_pending")
                set_project_state(conn, pid, "PAUSED", phase="paused_by_user")
        audit("project_pause", user["user_id"], pid, {}, client_ip(request))
    elif action == "resume":
        if p["state"] not in {"PAUSED", "BLOCKED"}:
            raise HTTPException(status_code=409, detail=f"cannot resume from {p['state']}")
        with db.tx() as conn:
            conn.execute("UPDATE projects SET control='', error=NULL, updated_at=? WHERE id=?", (now, pid))
            set_project_state(conn, pid, "RESUMING", phase="resume_pending")
        audit("project_resume", user["user_id"], pid, {}, client_ip(request))
    elif action == "stop":
        if p["state"] in {"COMPLETED", "STOPPED", "FAILED", "CANCELLED"}:
            return {"project": project_summary(p)}
        with db.tx() as conn:
            conn.execute("UPDATE projects SET control='stop', updated_at=? WHERE id=?", (now, pid))
            if not worker_online():
                set_project_state(conn, pid, "STOPPED", phase="stopped")
                conn.execute("UPDATE projects SET stopped_at=? WHERE id=?", (now, pid))
        audit("project_stop", user["user_id"], pid, {}, client_ip(request))
        emit("SYSTEM_WARNING", project_id=pid, severity="warning",
             payload={"message": "stop requested; external harness tasks may continue"})
    elif action == "cancel":
        if p["state"] in {"COMPLETED", "STOPPED", "FAILED", "CANCELLED"}:
            return {"project": project_summary(p)}
        with db.tx() as conn:
            set_project_state(conn, pid, "CANCELLED", phase="cancelled_by_user", reason="user cancelled")
            conn.execute("UPDATE projects SET control='', stopped_at=?, updated_at=? WHERE id=?", (now, now, pid))
            conn.execute(
                "UPDATE agent_tasks SET state='CANCELLED', updated_at=? WHERE project_id=? AND state IN ('QUEUED','CLAIMED','RUNNING','WAITING_FOR_HARNESS')",
                (now, pid),
            )
            conn.execute("UPDATE leases SET active=0 WHERE active=1 AND task_id IN (SELECT id FROM agent_tasks WHERE project_id=?)", (pid,))
            from ..events import emit_on

            emit_on(conn, "RESEARCH_CANCELLED", project_id=pid, payload={"by": user["username"]})
        audit("project_cancel", user["user_id"], pid, {}, client_ip(request))
    elif action == "archive":
        if p["state"] not in {"COMPLETED", "STOPPED", "FAILED", "BLOCKED", "READY", "DRAFT"}:
            raise HTTPException(status_code=409, detail="only inactive projects can be archived")
        db.get_conn().execute("UPDATE projects SET archived=1, updated_at=? WHERE id=?", (now, pid))
        audit("project_archive", user["user_id"], pid, {}, client_ip(request))
    else:
        raise HTTPException(status_code=400, detail="unknown action")
    return {"project": project_summary(project_or_404(pid))}


@router.get("/projects/{pid}/branches")
async def branches(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project_or_404(pid)
    rows = db.query("SELECT * FROM branches WHERE project_id=? ORDER BY created_at ASC", (pid,))
    for r in rows:
        r["best_config"] = db.json_load(r.pop("best_config_json"), {})
    return {"branches": rows}


@router.get("/projects/{pid}/hypotheses")
async def hypotheses(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project_or_404(pid)
    rows = db.query("SELECT * FROM hypotheses WHERE project_id=? ORDER BY created_at DESC", (pid,))
    for r in rows:
        r["evidence"] = db.json_load(r.pop("evidence_json"), [])
        r["estimated_cost"] = db.json_load(r.pop("estimated_cost_json"), {})
        r["parent_refs"] = db.json_load(r.pop("parent_refs_json"), [])
    return {"hypotheses": rows}


@router.get("/projects/{pid}/experiments")
async def experiments(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project_or_404(pid)
    return {"experiments": experiment_row(pid)}


@router.get("/projects/{pid}/findings")
async def findings(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project_or_404(pid)
    rows = db.query("SELECT * FROM findings WHERE project_id=? ORDER BY created_at DESC", (pid,))
    for r in rows:
        r["evidence_refs"] = db.json_load(r.pop("evidence_refs_json"), [])
    return {"findings": rows}


@router.get("/projects/{pid}/memory")
async def memory(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project_or_404(pid)
    rows = db.query("SELECT * FROM research_memory WHERE project_id=? ORDER BY created_at DESC LIMIT 200", (pid,))
    for r in rows:
        r["refs"] = db.json_load(r.pop("refs_json"), [])
    lit = db.query("SELECT * FROM literature WHERE project_id=? ORDER BY created_at DESC", (pid,))
    return {"memory": rows, "literature": lit}


@router.get("/projects/{pid}/artifacts")
async def artifacts(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project_or_404(pid)
    rows = db.query("SELECT id,project_id,experiment_id,kind,sha256,size_bytes,mime,created_at FROM artifacts WHERE project_id=? ORDER BY created_at DESC", (pid,))
    return {"artifacts": rows}


@router.get("/projects/{pid}/graph")
async def graph(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    return build_graph(pid)


@router.get("/projects/{pid}/report")
async def report(pid: str, request: Request, refresh: bool = False) -> dict[str, Any]:
    await current_auth(request)
    project_or_404(pid)
    result = generate_report(pid)
    return {"report": result, "cached": False}


@router.get("/projects/{pid}/chat")
async def chat_history(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project_or_404(pid)
    rows = db.query("SELECT * FROM chat_messages WHERE project_id=? ORDER BY created_at ASC LIMIT 200", (pid,))
    for r in rows:
        r["refs"] = db.json_load(r.pop("refs_json"), [])
    return {"messages": rows}


def _answer(pid: str, question: str) -> tuple[str, list[dict[str, Any]]]:
    p = project_or_404(pid)
    q = question.lower()
    goal = db.json_load(p["goal_json"], {})
    baseline = db.json_load(p["baseline_json"], {})
    final = db.json_load(p["final_json"], {})
    bstat = budget.budget_status(p)
    refs: list[dict[str, Any]] = []
    best = db.query_one(
        """SELECT pl.id, pl.name, res.candidate_score, res.baseline_score, res.improvement, d.decision, r.commit_ref
           FROM experiment_plans pl LEFT JOIN experiment_runs r ON r.experiment_id=pl.id
           LEFT JOIN experiment_results res ON res.run_id=r.id LEFT JOIN decisions d ON d.experiment_id=pl.id
           WHERE pl.project_id=? AND d.decision IN ('accept','accept_provisional') ORDER BY res.candidate_score DESC LIMIT 1""",
        (pid,),
    )
    rejects = db.query(
        """SELECT pl.id, pl.name, res.improvement, d.reason FROM experiment_plans pl
           LEFT JOIN experiment_runs r ON r.experiment_id=pl.id
           LEFT JOIN experiment_results res ON res.run_id=r.id
           LEFT JOIN decisions d ON d.experiment_id=pl.id
           WHERE pl.project_id=? AND d.decision IN ('reject','investigate') ORDER BY pl.created_at DESC LIMIT 5""",
        (pid,),
    )
    recent = db.query("SELECT type,payload_json,ts FROM events WHERE project_id=? ORDER BY seq DESC LIMIT 6", (pid,))
    for e in recent:
        e["payload"] = db.json_load(e.pop("payload_json"), {})

    if any(k in q for k in ("预算", "budget", "token", "费用", "成本", "cost")):
        text = (
            f"预算状态：实验 {bstat['experiments_used']}/{bstat['limits']['max_experiments']}，"
            f"Agent 任务 {bstat['agent_tasks_used']}/{bstat['limits']['max_agent_tasks']}，"
            f"运行 {bstat['runtime_hours_used']}h/{bstat['limits']['max_runtime_hours']}h。"
            f"Token 观测：{'已观测 ' + str(bstat['tokens_input']) + ' in / ' + str(bstat['tokens_output']) + ' out' if bstat['tokens_observed'] else '未知（没有已验证 Harness 调用）'}。"
            "预算提高需要用户批准；不会自动购买额度。"
        )
        refs = [{"type": "budget", "id": pid}]
        return text, refs
    if any(k in q for k in ("失败", "fail", "reject", "负结果", "没用")):
        if not rejects:
            return "当前没有记录到被拒绝的实验。", []
        lines = ["最近的负结果/拒绝记录："]
        for r in rejects:
            lines.append(f"- {r['name']}（Δ={r['improvement']}）：{r['reason']}")
            refs.append({"type": "experiment", "id": r["id"]})
        return "\n".join(lines), refs
    if any(k in q for k in ("评估", "evaluator", "指标", "metric", "holdout", "泛化")):
        h = final.get("holdout") or {}
        text = (
            f"评估器：{db.json_load(p['config_json'], {}).get('evaluation', {}).get('profile', '—')}。"
            f"数据集：{baseline.get('dataset', {}).get('name', '—')}，hash {baseline.get('dataset', {}).get('sha256', '—')[:16]}…。"
            f"基线 dev macro-F1={baseline.get('score')}。"
            + (f"Holdout：baseline {h.get('baseline', {}).get('macro_f1')} → candidate {h.get('candidate', {}).get('macro_f1')}，"
               f"verified={h.get('verified')}。" if h else "Holdout 尚未执行（冻结方案后只执行一次）。")
        )
        return text, [{"type": "artifact", "id": baseline.get("artifact_id")}] if baseline.get("artifact_id") else []
    if any(k in q for k in ("最优", "best", "最好", "方案", "solution")):
        if not best:
            return "当前还没有被接受的候选；基线仍是保留方案。", []
        refs = [{"type": "experiment", "id": best["id"]}]
        text = (
            f"当前临时最优：{best['name']}，dev macro-F1 {best['candidate_score']}（基线 {best['baseline_score']}，"
            f"Δ={best['improvement']}，决策 {best['decision']}）。"
            + (f"Holdout 已验证分数 {final.get('holdout', {}).get('candidate', {}).get('macro_f1')}。" if final.get('holdout', {}).get('verified') else "尚未通过 holdout 最终验证，不能宣称为最终最优。")
        )
        return text, refs
    if any(k in q for k in ("下一步", "next", "建议", "怎么办")):
        if p["state"] == "READY":
            return "项目已就绪。点击 Start 启动；系统会先测基线，再进入实验循环。", []
        if p["state"] == "RUNNING":
            return "研究正在运行。可在 Experiments 查看每轮真实指标；暂停会在当前实验结束后生效。", []
        if p["state"] == "COMPLETED":
            return "研究已完成。请阅读 Report 的 holdout 结果与 Limitations，再决定是否开启新分支。", []
        if p["state"] == "BLOCKED":
            return f"项目被阻塞：{p['error'] or p['phase']}。修复配置或 Harness 后 Resume。", []
        return f"当前状态 {p['state']} / {p['phase']}。可查看实验表或报告获取细节。", []
    if any(k in q for k in ("进度", "status", "状态", "在做什么")):
        lines = [f"项目 {p['name']}：{p['state']} / {p['phase']}，最佳 dev 分数 {p['best_score']}，已验证分数 {p['verified_score']}。"]
        for e in recent:
            lines.append(f"- {e['ts']} · {e['type']}")
        return "\n".join(lines), recent and [{"type": "event", "id": str(e["ts"])} for e in recent[:1]] or []
    active = db.query_one("SELECT COUNT(*) AS n FROM experiment_plans WHERE project_id=?", (pid,))["n"]
    text = (
        f"{p['name']} 当前 {p['state']}，已完成 {active} 个实验。目标：{goal.get('objective', '—')}\n"
        f"可以问我：当前最优、失败原因、预算、评估可靠性、下一步建议。"
        "（本助手只读项目数据库，不调用模型，也不会执行命令。）"
    )
    return text, []


@router.post("/projects/{pid}/chat")
async def chat(pid: str, body: ChatBody, request: Request) -> dict[str, Any]:
    user = await current_auth(request)
    await csrf_protect(request, user)
    project_or_404(pid)
    text, refs = _answer(pid, body.question)
    now = now_iso()
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO chat_messages(id,project_id,role,content,refs_json,created_at) VALUES(?,?,?,?,?,?)",
            (new_id("msg"), pid, "user", body.question, "[]", now),
        )
        conn.execute(
            "INSERT INTO chat_messages(id,project_id,role,content,refs_json,created_at) VALUES(?,?,?,?,?,?)",
            (new_id("msg"), pid, "assistant", text, db.json_dump(refs), now_iso()),
        )
    return {"answer": text, "refs": refs, "read_only": True}


@router.get("/experiments")
async def all_experiments(request: Request, project_id: str | None = None, limit: int = 100) -> dict[str, Any]:
    await current_auth(request)
    limit = max(1, min(500, limit))
    if project_id:
        rows = experiment_row(project_id)[:limit]
    else:
        rows = db.query(
            """SELECT pl.*, res.candidate_score, res.baseline_score, res.improvement, d.decision, r.commit_ref,
                      pr.name AS project_name
               FROM experiment_plans pl JOIN projects pr ON pr.id=pl.project_id
               LEFT JOIN experiment_runs r ON r.experiment_id=pl.id
               LEFT JOIN experiment_results res ON res.run_id=r.id
               LEFT JOIN decisions d ON d.experiment_id=pl.id
               WHERE pl.status NOT IN ('final_verification')
               ORDER BY pl.created_at DESC LIMIT ?""",
            (limit,),
        )
        for r in rows:
            r["treatment"] = db.json_load(r.pop("treatment_json"), {})
            r["metrics"] = db.json_load(r.pop("metrics_json"), {})
            r["budget"] = db.json_load(r.pop("budget_json"), {})
            r["variables"] = db.json_load(r.pop("variables_json"), {})
            r["control"] = db.json_load(r.pop("control_json"), {})
            r["seeds"] = db.json_load(r.pop("seeds_json"), [])
            r["allowed_paths"] = db.json_load(r.pop("allowed_paths_json"), [])
    return {"experiments": rows}


@router.get("/experiments/{eid}")
async def experiment_detail(eid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    plan = db.query_one("SELECT * FROM experiment_plans WHERE id=?", (eid,))
    if not plan:
        raise HTTPException(status_code=404, detail="experiment not found")
    for key in ("control_json", "treatment_json", "variables_json", "metrics_json", "seeds_json", "budget_json", "allowed_paths_json"):
        plan[key.replace("_json", "")] = db.json_load(plan.pop(key), {})
    runs = db.query("SELECT * FROM experiment_runs WHERE experiment_id=? ORDER BY attempt ASC", (eid,))
    for r in runs:
        r["config"] = db.json_load(r.pop("config_json"), {})
        r["metrics"] = db.json_load(r.pop("metrics_json"), {})
        r["checks"] = db.json_load(r.pop("checks_json"), {})
        r["resource_usage"] = db.json_load(r.pop("resource_usage_json"), {})
    results = db.query("SELECT * FROM experiment_results WHERE experiment_id=? ORDER BY created_at DESC", (eid,))
    for r in results:
        r["metrics"] = db.json_load(r.pop("metrics_json"), {})
        r["checks"] = db.json_load(r.pop("checks_json"), {})
        r["limitations"] = db.json_load(r.pop("limitations_json"), [])
    decisions = db.query("SELECT * FROM decisions WHERE experiment_id=?", (eid,))
    for d in decisions:
        d["evidence_refs"] = db.json_load(d.pop("evidence_refs_json"), [])
    arts = db.query(
        "SELECT id,kind,sha256,size_bytes,mime,created_at FROM artifacts WHERE experiment_id=? ORDER BY created_at DESC",
        (eid,),
    )
    return {"experiment": plan, "runs": runs, "results": results, "decisions": decisions, "artifacts": arts,
            "diff": _diff(plan.get("control", {}), plan.get("treatment", {}))}


def _flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.update(_flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out


def _diff(control: dict[str, Any], treatment: dict[str, Any]) -> list[dict[str, Any]]:
    a, b = _flatten(control), _flatten(treatment)
    changes = []
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k):
            changes.append({"path": k, "control": a.get(k), "treatment": b.get(k)})
    return changes


@router.post("/experiments/{eid}/reproduce")
async def reproduce(eid: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    plan = db.query_one("SELECT * FROM experiment_plans WHERE id=?", (eid,))
    if not plan:
        raise HTTPException(status_code=404, detail="experiment not found")
    if plan["status"] == "final_verification":
        raise HTTPException(status_code=409, detail="holdout reproduction is restricted; use the audited CLI workflow")
    stored = db.query_one(
        "SELECT res.* FROM experiment_results res WHERE res.experiment_id=? ORDER BY res.created_at DESC LIMIT 1",
        (eid,),
    )
    config = db.json_load(plan["treatment_json"], {})
    project = project_or_404(plan["project_id"])
    from ..research.engine import Engine

    engine = Engine(once=True)
    result = await asyncio.to_thread(
        engine._eval, project, config, label=f"reproduce_{eid}", split="dev", bootstrap_seed=11
    )
    reproduced = (result.get("result") or {}).get("candidate", {})
    ok = bool(result.get("ok") and stored and reproduced.get("macro_f1") == stored["candidate_score"])
    audit("experiment_reproduce", user["user_id"], eid,
          {"ok": ok, "score": reproduced.get("macro_f1"), "stored": stored["candidate_score"] if stored else None},
          client_ip(request))
    emit("SYSTEM_WARNING", project_id=project["id"], severity="info",
         payload={"message": "reproduction executed", "experiment_id": eid, "match": ok,
                  "score": reproduced.get("macro_f1")})
    return {
        "ok": ok,
        "reproduced_score": reproduced.get("macro_f1"),
        "stored_score": stored["candidate_score"] if stored else None,
        "match": ok,
        "duration_s": result.get("duration_s"),
        "stderr": (result.get("stderr") or "")[-1000:],
    }





