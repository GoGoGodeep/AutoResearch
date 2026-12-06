from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import psutil
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import budget, db, resources
from ..artifacts import get_artifact, put_json, read_bytes
from ..bridge.service import BridgeError, cancel_task, create_task, import_result
from ..config import ROOT, get_settings, new_id, now_iso
from ..events import audit, emit, recent_events
from ..harness.discovery import discover_all, discover_provider
from ..harness.verification import apply_verification
from ..security import create_api_token
from .deps import admin_auth, client_ip, csrf_protect, current_auth, project_or_404, worker_auth, worker_online
from .serializers import overview as build_overview

router = APIRouter(prefix="/api", tags=["ops"])


def _worker(provider: str) -> dict[str, Any] | None:
    return db.query_one("SELECT * FROM harness_workers WHERE provider=?", (provider,))


def _task_view(t: dict[str, Any]) -> dict[str, Any]:
    t["envelope"] = db.json_load(t.pop("envelope_json"), {})
    t["result"] = db.json_load(t.pop("result_json"), {})
    return t


@router.get("/overview")
async def overview(request: Request) -> dict[str, Any]:
    await current_auth(request)
    return build_overview()


@router.get("/harnesses")
async def harnesses(request: Request) -> dict[str, Any]:
    await current_auth(request)
    rows = db.query("SELECT * FROM harness_workers ORDER BY display_name")
    for r in rows:
        r["capabilities"] = db.json_load(r.pop("capabilities_json"), {})
        r["capabilities"]["capabilities"] = apply_verification(
            r["provider"], r["capabilities"].get("capabilities", {})
        )
        r["config"] = db.json_load(r.pop("config_json"), {})
        counts = db.query(
            "SELECT state, COUNT(*) AS n FROM agent_tasks WHERE assigned_worker_id=? GROUP BY state", (r["provider"],)
        )
        r["task_counts"] = {x["state"]: x["n"] for x in counts}
        last = db.query_one(
            "SELECT ts,type FROM events WHERE task_id IN (SELECT id FROM agent_tasks WHERE assigned_worker_id=?) ORDER BY seq DESC LIMIT 1",
            (r["provider"],),
        )
        r["last_event"] = last
        r["bridge_online"] = True
        r["external_trigger_verified"] = False
        r["health_url"] = f"/api/harnesses/{r['provider']}/health"
    return {"harnesses": rows, "worker_online": worker_online()}


@router.post("/harnesses/discover")
async def harness_discover(request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    result = discover_all(store=True)
    for provider, data in result["providers"].items():
        emit("HARNESS_DISCONNECTED" if not data["process_running"] else "HARNESS_CONNECTED",
             severity="info", payload={"provider": provider, "version": data["version"],
                                       "process_running": data["process_running"]})
    audit("harness_discover", user["user_id"], "harnesses", {}, client_ip(request))
    return result


@router.get("/harnesses/{provider}/health")
async def harness_health(provider: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    if provider not in {"workbuddy", "qwen_work", "doubao_work"}:
        raise HTTPException(status_code=404, detail="unknown provider")
    return {"health": discover_provider(provider), "worker_online": worker_online(), "checked_at": now_iso()}


class TestTaskBody(BaseModel):
    mode: str = "manual"


@router.post("/harnesses/{provider}/test-task")
async def harness_test_task(provider: str, body: TestTaskBody, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    if provider not in {"workbuddy", "qwen_work", "doubao_work"}:
        raise HTTPException(status_code=404, detail="unknown provider")
    if body.mode not in {"manual", "file"}:
        raise HTTPException(status_code=400, detail="test tasks support manual/file handoff only")
    projects = db.query("SELECT * FROM projects ORDER BY created_at LIMIT 1")
    if not projects:
        raise HTTPException(status_code=400, detail="create a project first")
    nonce = new_id("nonce")
    objective = (
        f"Minimal capability test. Read this task, then return JSON with structured_result.nonce = '{nonce}' "
        "and structured_result.echo = 'ok'. Do not perform research, do not use external tools, and do not loop."
    )
    task = create_task(
        projects[0]["id"], role="worker_selftest", provider=provider, objective=objective,
        mode=body.mode, created_by=user["user_id"], test_nonce=nonce,
    )
    audit("harness_test_task", user["user_id"], task["task_id"], {"provider": provider, "nonce": nonce},
          client_ip(request))
    return {**task, "nonce": nonce,
            "verification": "PASS only after a real result with this nonce is imported and matches"}


@router.get("/tasks")
async def tasks(request: Request, project_id: str | None = None, state: str | None = None,
                limit: int = 100) -> dict[str, Any]:
    await current_auth(request)
    sql = "SELECT * FROM agent_tasks WHERE 1=1"
    params: list[Any] = []
    if project_id:
        sql += " AND project_id=?"
        params.append(project_id)
    if state:
        sql += " AND state=?"
        params.append(state)
    sql += " ORDER BY created_at DESC LIMIT ?"
    params.append(max(1, min(500, limit)))
    rows = db.query(sql, params)
    return {"tasks": [_task_view(t) for t in rows]}


@router.get("/tasks/{tid}")
async def task_detail(tid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    t = db.query_one("SELECT * FROM agent_tasks WHERE id=?", (tid,))
    if not t:
        raise HTTPException(status_code=404, detail="task not found")
    leases = db.query("SELECT id,worker_id,fencing_token,issued_at,expires_at,active FROM leases WHERE task_id=? ORDER BY fencing_token DESC", (tid,))
    attempts = db.query("SELECT * FROM task_attempts WHERE task_id=? ORDER BY attempt DESC", (tid,))
    return {"task": _task_view(t), "leases": leases, "attempts": attempts}


class ImportBody(BaseModel):
    result: dict[str, Any]


@router.post("/tasks/{tid}/import-result")
async def task_import(tid: str, body: ImportBody, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    try:
        res = import_result(tid, body.result, source="manual-admin")
    except BridgeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit("task_result_imported", user["user_id"], tid, {"duplicate": res.get("duplicate")}, client_ip(request))
    return res


@router.post("/tasks/{tid}/cancel")
async def task_cancel(tid: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    try:
        res = cancel_task(tid, by=user["username"])
    except BridgeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    audit("task_cancel", user["user_id"], tid, {}, client_ip(request))
    return res


@router.get("/events")
async def events(request: Request, since: int = 0, project_id: str | None = None,
                 limit: int = 100) -> dict[str, Any]:
    await current_auth(request)
    rows = recent_events(project_id, since=since, limit=limit)
    return {"events": rows, "latest": rows[-1]["seq"] if rows else since}


async def _check_stream_auth(request: Request) -> dict[str, Any]:
    from ..security import resolve_session

    session = resolve_session(request.cookies.get(get_settings().session_cookie))
    if not session:
        raise HTTPException(status_code=401, detail="authentication required")
    return session


@router.get("/events/stream")
async def event_stream(request: Request, since: int = 0, project_id: str | None = None):
    await _check_stream_auth(request)
    header = request.headers.get("last-event-id", "")
    if header.isdigit():
        since = max(since, int(header))
    if since <= 0:
        row = db.query_one("SELECT COALESCE(MAX(seq),0) AS m FROM events")
        since = max(0, int(row["m"]) - 40)

    async def gen():
        last = since
        idle = 0
        while True:
            if await request.is_disconnected():
                break
            rows = await asyncio.to_thread(recent_events, project_id, last, 100)
            if rows:
                for e in rows:
                    last = e["seq"]
                    yield f"id: {e['seq']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n"
                idle = 0
            else:
                idle += 1
                if idle >= 12:
                    idle = 0
                    yield ": heartbeat\n\n"
            await asyncio.sleep(1.0)

    return StreamingResponse(
        gen(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.get("/resources")
async def resources_live(request: Request) -> dict[str, Any]:
    await current_auth(request)
    return {"sample": resources.sample(), "latest": resources.latest()}


@router.get("/resources/series")
async def resources_series(request: Request, minutes: int = 120) -> dict[str, Any]:
    await current_auth(request)
    return {"series": resources.series(minutes)}


@router.get("/resources/gpu-admission")
async def gpu_admission(request: Request, estimated_peak_mib: float | None = None) -> dict[str, Any]:
    await current_auth(request)
    ok, reason = resources.gpu_admission(estimated_peak_mib)
    return {"admitted": ok, "reason": reason, "reserve_mib": get_settings().gpu_reserve_mib}


@router.get("/budget")
async def budget_endpoint(request: Request, project_id: str) -> dict[str, Any]:
    await current_auth(request)
    p = project_or_404(project_id)
    return budget.budget_status(p)


class BudgetBody(BaseModel):
    max_experiments: int = Field(ge=0, le=200)
    max_agent_tasks: int = Field(ge=0, le=5000)
    max_runtime_hours: float = Field(ge=0, le=720)
    max_additional_paid_cost: float = Field(ge=0, le=100000)


@router.post("/projects/{pid}/budget")
async def budget_update(pid: str, body: BudgetBody, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    p = project_or_404(pid)
    active = p["state"] in {"BASELINING", "RUNNING", "PLANNING", "EXECUTING", "EVALUATING", "VERIFYING", "DECIDING", "RECORDING"}
    new_budget = body.model_dump()
    if active or body.max_experiments > int(db.json_load(p["budget_json"], {}).get("max_experiments", 0)) or body.max_agent_tasks > int(db.json_load(p["budget_json"], {}).get("max_agent_tasks", 0)):
        approval_id = new_id("apr")
        db.get_conn().execute(
            "INSERT INTO approvals(id,project_id,kind,title,detail_json,state,requested_by,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (approval_id, pid, "budget_increase", "提高研究预算", db.json_dump({"budget": new_budget, "previous": db.json_load(p["budget_json"], {})}),
             "pending", user["user_id"], now_iso()),
        )
        emit("APPROVAL_REQUIRED", project_id=pid, severity="warning",
             payload={"approval_id": approval_id, "kind": "budget_increase"})
        audit("budget_approval_requested", user["user_id"], pid, {"approval_id": approval_id}, client_ip(request))
        return {"pending_approval": approval_id}
    db.get_conn().execute("UPDATE projects SET budget_json=?, updated_at=? WHERE id=?",
                          (db.json_dump(new_budget), now_iso(), pid))
    emit("BUDGET_UPDATED", project_id=pid, payload={"budget": new_budget})
    audit("budget_updated", user["user_id"], pid, {"budget": new_budget}, client_ip(request))
    return {"budget": new_budget}


@router.get("/approvals")
async def approvals(request: Request, state: str | None = None) -> dict[str, Any]:
    await current_auth(request)
    sql = "SELECT a.*, p.name AS project_name FROM approvals a LEFT JOIN projects p ON p.id=a.project_id"
    params: list[Any] = []
    if state:
        sql += " WHERE a.state=?"
        params.append(state)
    sql += " ORDER BY a.created_at DESC LIMIT 200"
    rows = db.query(sql, params)
    for r in rows:
        r["detail"] = db.json_load(r.pop("detail_json"), {})
    return {"approvals": rows}


@router.post("/approvals/{aid}/decide")
async def approval_decide(aid: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    body = await request.json()
    decision = str(body.get("decision", "")).lower()
    if decision not in {"approve", "reject"}:
        raise HTTPException(status_code=400, detail="decision must be approve/reject")
    a = db.query_one("SELECT * FROM approvals WHERE id=?", (aid,))
    if not a or a["state"] != "pending":
        raise HTTPException(status_code=404, detail="pending approval not found")
    detail = db.json_load(a["detail_json"], {})
    if decision == "approve" and a["kind"] == "budget_increase":
        db.get_conn().execute("UPDATE projects SET budget_json=?, updated_at=? WHERE id=?",
                              (db.json_dump(detail.get("budget", {})), now_iso(), a["project_id"]))
        emit("BUDGET_UPDATED", project_id=a["project_id"], payload={"budget": detail.get("budget")})
    db.get_conn().execute("UPDATE approvals SET state=?, decided_by=?, decided_at=? WHERE id=?",
                          (("approved" if decision == "approve" else "rejected"), user["user_id"], now_iso(), aid))
    audit(f"approval_{decision}", user["user_id"], aid, {"kind": a["kind"]}, client_ip(request))
    return {"approval": aid, "state": "approved" if decision == "approve" else "rejected"}


@router.get("/tokens")
async def tokens(request: Request) -> dict[str, Any]:
    await admin_auth(request)
    rows = db.query("SELECT id,name,role,worker_provider,created_at,last_used_at,revoked_at FROM api_tokens ORDER BY created_at DESC")
    return {"tokens": rows}


class TokenBody(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    worker_provider: str = Field(pattern="^(workbuddy|qwen_work|doubao_work)$")


@router.post("/tokens")
async def token_create(body: TokenBody, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    token = create_api_token(body.name, "worker", body.worker_provider)
    audit("worker_token_created", user["user_id"], token["id"], {"provider": body.worker_provider}, client_ip(request))
    return {"token": token, "note": "store this secret now; it is not shown again"}


@router.get("/artifacts/{aid}")
async def artifact_meta(aid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    row = get_artifact(aid)
    if not row:
        raise HTTPException(status_code=404, detail="artifact not found")
    row.pop("path", None)
    return {"artifact": row}


@router.get("/artifacts/{aid}/download")
async def artifact_download(aid: str, request: Request) -> Response:
    await current_auth(request)
    row = get_artifact(aid)
    if not row:
        raise HTTPException(status_code=404, detail="artifact not found")
    try:
        data = read_bytes(aid)
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    suffix = Path(row["path"]).suffix or ".bin"
    return Response(
        content=data, media_type=row["mime"] or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{row["sha256"][:12]}{suffix}"'},
    )


@router.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "version": "0.1.0", "time": now_iso(), "worker_online": worker_online()}


@router.get("/system/info")
async def system_info(request: Request) -> dict[str, Any]:
    await admin_auth(request)
    settings = get_settings()
    git = None
    try:
        from ..experiments.gitops import git_exe

        exe = git_exe()
        if exe:
            p = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace")
            git = p.stdout.strip()
    except Exception:
        git = None
    node = None
    try:
        p = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace")
        node = p.stdout.strip()
    except Exception:
        pass
    return {
        "app": "Auto Research Lab 0.1.0",
        "python": sys.version.split()[0],
        "node": node,
        "git": git,
        "sandbox_mode": settings.sandbox_mode,
        "data_dir": "runs/",
        "db": "runs/auto_research.db",
        "worker_online": worker_online(),
        "lan": settings.public_dict()["web"],
        "gpu": resources.gpu_sample(),
        "cpu_count": psutil.cpu_count(),
        "ram_total_mb": round(psutil.virtual_memory().total / 1024 / 1024, 1),
        "disk_free_gb": round(psutil.disk_usage(str(settings.data_dir.anchor or "C:\\")).free / 1024 / 1024 / 1024, 2),
        "docker": False,
        "wsl": False,
    }


@router.get("/audit")
async def audit_log(request: Request, limit: int = 100) -> dict[str, Any]:
    await admin_auth(request)
    rows = db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (max(1, min(500, limit)),))
    for r in rows:
        r["detail"] = db.json_load(r.pop("detail_json"), {})
    return {"audit": rows}


@router.get("/settings")
async def public_settings(request: Request) -> dict[str, Any]:
    await current_auth(request)
    settings = get_settings()
    return {"settings": settings.public_dict(), "authentication_required": settings.authentication_required}


@router.get("/search")
async def search(request: Request, q: str = Query(min_length=1, max_length=120)) -> dict[str, Any]:
    await current_auth(request)
    like = f"%{q}%"
    projects = db.query("SELECT id,name,state FROM projects WHERE name LIKE ? LIMIT 10", (like,))
    hypotheses = db.query("SELECT id,project_id,title,status FROM hypotheses WHERE title LIKE ? OR hypothesis LIKE ? LIMIT 20", (like, like))
    findings = db.query("SELECT id,project_id,title,statement,status FROM findings WHERE title LIKE ? OR statement LIKE ? LIMIT 20", (like, like))
    experiments = db.query("SELECT id,project_id,name,status FROM experiment_plans WHERE name LIKE ? LIMIT 20", (like,))
    return {"projects": projects, "hypotheses": hypotheses, "findings": findings, "experiments": experiments}


def _gpu_smoke_subprocess() -> dict[str, Any]:
    env = {
        "PYTHONPATH": str(ROOT / "src"),
        "PYTHONIOENCODING": "utf-8",
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "PATH": os.environ.get("PATH", ""),
        "USERPROFILE": os.environ.get("USERPROFILE", ""),
    }
    code = "import json;from auto_research.gpu_smoke import run;print(json.dumps(run()))"
    try:
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           timeout=90, encoding="utf-8", errors="replace", env=env)
        data = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
        data["exit_code"] = p.returncode
        data["stderr"] = p.stderr[-1000:]
        return data
    except Exception as exc:
        return {"ok": False, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}


@router.post("/gpu/smoke")
async def gpu_smoke(request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    result = await asyncio.to_thread(_gpu_smoke_subprocess)
    art = put_json(result, kind="gpu_smoke")
    emit("SYSTEM_WARNING" if not result.get("ok") else "GPU_RESOURCE_UPDATED", severity="info",
         payload={"gpu_smoke": result.get("status"), "artifact_id": art["id"]})
    audit("gpu_smoke", user["user_id"], "gpu", {"status": result.get("status")}, client_ip(request))
    return {"result": result, "artifact_id": art["id"]}


@router.post("/gpu/oom-probe")
async def gpu_oom(request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    env = {
        "PYTHONPATH": str(ROOT / "src"),
        "PYTHONIOENCODING": "utf-8",
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "PATH": os.environ.get("PATH", ""),
    }
    code = "import json;from auto_research.gpu_smoke import oom_probe;print(json.dumps(oom_probe()))"
    try:
        p = await asyncio.to_thread(
            subprocess.run, [sys.executable, "-c", code], capture_output=True, text=True,
            timeout=90, encoding="utf-8", errors="replace", env=env,
        )
        data = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception as exc:
        data = {"ok": False, "status": "failed", "error": str(exc)}
    art = put_json(data, kind="gpu_oom_probe")
    audit("gpu_oom_probe", user["user_id"], "gpu", {"status": data.get("status")}, client_ip(request))
    return {"result": data, "artifact_id": art["id"]}


@router.get("/bridge/status")
async def bridge_status(request: Request) -> dict[str, Any]:
    await current_auth(request)
    settings = get_settings()
    projects = db.query("SELECT id,name FROM projects")
    out = []
    for p in projects:
        root = settings.bridge_dir / p["id"]
        counts = {}
        for sub in ("inbox", "processing", "outbox", "archive", "quarantine"):
            d = root / sub
            counts[sub] = len(list(d.glob("*"))) if d.exists() else 0
        out.append({"project_id": p["id"], "name": p["name"], **counts})
    return {"bridge": out, "worker_online": worker_online()}


