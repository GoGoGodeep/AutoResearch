"""One-call research quickstart: Markdown -> project -> review -> preflight -> start.

This module orchestrates existing services.  It never bypasses the scientific
field gate, preflight, holdout protection or the evidence rules.  When a
resource is missing, the result is a blocked project with concrete blockers,
not a fabricated run.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from .. import budget, db
from ..config import new_id, now_iso
from ..events import emit, emit_on
from ..research.schema import default_protocol, default_resources
from ..state import set_project_state
from . import preparation
from .preflight import latest_report, preflight_gate
from .spec_import import service as spec_import

TERMINAL_PROJECT_STATES = {"COMPLETED", "STOPPED", "FAILED", "CANCELLED"}


def _suggest_name(files: list[dict[str, str]]) -> str:
    main = next((f for f in files if f.get("filename", "").lower() == "program.md"), files[0] if files else {})
    content = str(main.get("content") or "")
    match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)
    if match:
        return match.group(1).strip()[:120]
    filename = str(main.get("filename") or "program.md")
    return Path(filename).stem[:120] or "导入的研究项目"


def create_import_project(*, name: str, actor: str | None = None, research_type: str = "algorithm_optimization") -> dict[str, Any]:
    pid = new_id("prj")
    bid = new_id("br")
    now = now_iso()
    protocol = default_protocol(research_type)
    protocol["definition"]["name"] = name
    protocol["provenance"]["planner"] = "not_generated"
    resources = default_resources(research_type)
    builder = {
        "schema": "research_builder.v1",
        "mode": "import",
        "step": 1,
        "created_at": now,
        "updated_at": now,
        "interactions": [],
    }
    with db.tx() as conn:
        conn.execute(
            """INSERT INTO projects(id,name,description,state,phase,goal_json,config_json,budget_json,routing_json,
               baseline_json,final_json,current_branch_id,created_by,created_at,updated_at,research_type,creation_mode,
               protocol_json,resources_json,preflight_json,builder_json,protocol_version,workspace_ref)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                pid, name, "", "DRAFT", "quickstart_draft", "{}", "{}", "{}", "{}", "{}", "{}",
                bid, actor, now, now, research_type, "import",
                db.json_dump(protocol), db.json_dump(resources), "{}", db.json_dump(builder), 0,
                f"runs/workspaces/{pid}/repo",
            ),
        )
        conn.execute(
            "INSERT INTO branches(id,project_id,name,state,is_primary,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            (bid, pid, "primary", "active", 1, now, now),
        )
        emit_on(conn, "PROJECT_CREATED", project_id=pid, payload={
            "name": name, "builder": True, "creation_mode": "import", "research_type": research_type,
            "quickstart": True,
        })
        emit_on(conn, "QUICKSTART_CREATED", project_id=pid, payload={"name": name})
    return dict(db.query_one("SELECT * FROM projects WHERE id=?", (pid,)))


def _refresh(project_id: str) -> dict[str, Any]:
    return dict(db.query_one("SELECT * FROM projects WHERE id=?", (project_id,)))


def _block_project(project_id: str, reason: str) -> None:
    """Persist a blocked preparation state instead of leaving the project mid-flight.

    A protocol that still needs an executable Baseline/Evaluator cannot be
    frozen.  Returning only an error string left the project in DESIGNING, so
    the timeline showed "冻结与准备 · 进行中" forever while nothing was running.
    """
    now = now_iso()
    with db.tx() as conn:
        try:
            set_project_state(conn, project_id, "BLOCKED", phase="preparation_required",
                              reason=reason[:200])
        except ValueError:
            conn.execute("UPDATE projects SET phase=?, updated_at=? WHERE id=?",
                         ("preparation_required", now, project_id))
        conn.execute("UPDATE projects SET error=?, updated_at=? WHERE id=?",
                     (reason[:2000], now, project_id))
    emit("PROJECT_BLOCKED", project_id=project_id, severity="warning",
         payload={"reason": reason[:500], "by": "quickstart"})


def _wait_job(job_id: str, wait_seconds: int) -> dict[str, Any]:
    deadline = time.monotonic() + max(0, int(wait_seconds or 0))
    while True:
        job = spec_import.get_job(job_id, sync=True)
        if not job:
            raise ValueError(f"导入任务不存在：{job_id}")
        semantic_status = (job.get("semantic") or {}).get("status")
        if semantic_status != "queued":
            return job
        if time.monotonic() >= deadline:
            return job
        time.sleep(1.0)


def _start_project(project: dict[str, Any], *, actor: str | None = None) -> None:
    pid = project["id"]
    fresh = _refresh(pid)
    cfg = db.json_load(fresh.get("config_json"), {})
    ok, reason = preflight_gate(fresh)
    if not ok:
        raise ValueError(f"预检未通过，不能启动正式研究：{reason}")
    if fresh["state"] != "READY":
        raise ValueError(f"项目尚未就绪（{fresh['state']}）；请先完成研究准备与预检")
    if cfg.get("demo") != "rule_router" and cfg.get("execution_adapter") != "command":
        raise ValueError(
            "该协议使用非内置 Evaluator，且没有可用的通用执行器。"
            "请配置已验证 Harness 执行器后再启动"
        )
    bstat = budget.budget_status(fresh)
    if int(bstat["limits"]["max_experiments"]) < 1:
        raise ValueError("max_experiments 必须大于 0")
    now = now_iso()
    with db.tx() as conn:
        set_project_state(conn, pid, "BASELINING", phase="baseline_pending")
        conn.execute(
            "UPDATE projects SET started_at=COALESCE(started_at,?), stopped_at=NULL, error=NULL, control='' WHERE id=?",
            (now, pid),
        )
    emit("RESEARCH_STARTED", project_id=pid, payload={"action": "start", "by": actor or "quickstart"})


def _summary(protocol: dict[str, Any], resources: dict[str, Any]) -> dict[str, Any]:
    research = protocol.get("research") or {}
    evaluation = research.get("evaluation") or {}
    optimization = research.get("optimization") or {}
    evaluator = evaluation.get("evaluator") or {}
    dataset = research.get("dataset") or {}
    baseline = research.get("baseline") or {}
    return {
        "name": (protocol.get("definition") or {}).get("name"),
        "primary_metric": optimization.get("primary_metric"),
        "direction": optimization.get("direction"),
        "minimum_improvement": optimization.get("minimum_improvement"),
        "dataset": {
            "name": dataset.get("name"), "kind": dataset.get("kind"),
            "size": dataset.get("size"), "split": dataset.get("split"),
        },
        "baseline": {"name": baseline.get("name"), "kind": baseline.get("kind")},
        "evaluator": {"kind": evaluator.get("kind"), "command": evaluator.get("command")},
        "metrics": len(evaluation.get("metrics") or []),
        "experiment_budget": resources.get("experiment_budget"),
        "wall_time_hours": resources.get("wall_time_hours"),
        "preparation_budget": resources.get("preparation_budget"),
        "harnesses": [
            item.get("provider") for item in (resources.get("harnesses") or [])
            if isinstance(item, dict) and item.get("enabled")
        ],
    }


def _response(
    project: dict[str, Any],
    job: dict[str, Any] | None,
    *,
    started: bool = False,
    error: str | None = None,
) -> dict[str, Any]:
    fresh = _refresh(project["id"])
    job = job or {}
    validation = job.get("validation") or {}
    semantic = job.get("semantic") or {}
    semantic_status = semantic.get("status")
    report = latest_report(fresh["id"]) or {}
    blocking: list[dict[str, Any]] = []
    if semantic_status == "queued":
        blocking.append({
            "id": "agent.pending",
            "detail": "Agent 仍在起草研究协议；任务 " + str(semantic.get("task_id") or ""),
        })
    for issue in validation.get("errors") or []:
        blocking.append({
            "id": str(issue.get("code") or "validation_error"),
            "path": issue.get("path"),
            "detail": issue.get("message"),
        })
    for item in report.get("blocking") or []:
        blocking.append({"id": item.get("id"), "detail": item.get("detail")})
    for task in (job.get("missing") or {}).get("preparation_tasks") or []:
        blocking.append({
            "id": "preparation",
            "path": task.get("source_field"),
            "detail": task.get("title") or task.get("detail") or "需要研究准备",
        })
    # Stable de-duplication by (id, detail).
    seen = set()
    deduped = []
    for item in blocking:
        key = (item.get("id"), item.get("detail"))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    protocol = ((job.get("parsed") or {}).get("protocol") or {})
    resources = ((job.get("parsed") or {}).get("resources") or {})
    if not protocol:
        protocol = db.json_load(fresh.get("protocol_json"), {}) or {}
        resources = db.json_load(fresh.get("resources_json"), {}) or {}
    ready = fresh["state"] in {"READY", "BASELINING", "RUNNING", "PLANNING", "WAITING_FOR_AGENT"} or started
    return {
        "project_id": fresh["id"],
        "job_id": job.get("id"),
        "project_state": fresh["state"],
        "job_state": job.get("state"),
        "started": started,
        "waiting_for_agent": semantic_status == "queued",
        "mode": (db.json_load(fresh.get("builder_json"), {}) or {}).get("import_mode")
                or semantic.get("mode")
                or "deterministic",
        "readiness": {
            "ready": ready,
            "blocking": deduped,
            "confirm_required": len((job.get("review") or {}).get("review_required") or []),
            "warnings": (validation.get("summary") or {}).get("warnings", 0),
            "preparation": (validation.get("summary") or {}).get("preparation", 0),
            "semantic_status": semantic_status,
            "task_id": semantic.get("task_id"),
            "preflight_passed": bool(report.get("passed")) if report else None,
        },
        "summary": _summary(protocol, resources) if (protocol and semantic_status != "queued") else None,
        "error": error or fresh.get("error"),
    }


def quickstart(
    files: list[dict[str, str]],
    *,
    mode: str = "deterministic",
    allow_external_transfer: bool = False,
    provider: str | None = None,
    start: bool = True,
    wait_seconds: int = 0,
    actor: str | None = None,
) -> dict[str, Any]:
    if mode not in {"deterministic", "agent_first"}:
        raise ValueError(f"未知导入模式：{mode}")
    if mode == "agent_first" and not allow_external_transfer:
        raise ValueError("agent_first 需要单独授权外部传输：allow_external_transfer=true")
    if not files:
        raise ValueError("至少需要一个 Markdown 文件")
    name = _suggest_name(files)
    project = create_import_project(name=name, actor=actor)
    job = spec_import.create_job(
        project, files,
        allow_external_transfer=allow_external_transfer,
        provider=provider, mode=mode, actor=actor, run_async=False,
    )
    builder = db.json_load(project.get("builder_json"), {}) or {}
    builder["import_mode"] = mode
    builder["import_job_id"] = job["id"]
    with db.tx() as conn:
        conn.execute(
            "UPDATE projects SET builder_json=?, updated_at=? WHERE id=?",
            (db.json_dump(builder), now_iso(), project["id"]),
        )
    return drive(project["id"], job_id=job["id"], start=start, wait_seconds=wait_seconds, actor=actor)


def drive(project_id: str, *, job_id: str | None = None, start: bool = True,
          wait_seconds: int = 0, actor: str | None = None) -> dict[str, Any]:
    project = _refresh(project_id)
    if not job_id:
        row = db.query_one(
            "SELECT id FROM import_spec_jobs WHERE project_id=? ORDER BY version DESC LIMIT 1",
            (project_id,),
        )
        job_id = row["id"] if row else None
    if not job_id:
        raise ValueError("项目没有可继续的导入任务")
    job = _wait_job(job_id, wait_seconds)
    semantic_status = (job.get("semantic") or {}).get("status")

    if semantic_status == "queued":
        return _response(project, job, started=False)
    if project.get("creation_mode") == "import" and project.get("builder_json"):
        builder = db.json_load(project.get("builder_json"), {}) or {}
        if builder.get("import_mode") == "agent_first" and semantic_status != "completed":
            return _response(project, job, started=False)

    if job.get("state") in {"REVIEW_REQUIRED", "PARTIAL_SUCCESS"}:
        try:
            job = spec_import.confirm_job(project, job_id, actor=actor)
        except (ValueError, PermissionError) as exc:
            return _response(project, job, started=False, error=str(exc))
        project = _refresh(project_id)

    if project.get("state") == "DRAFT" or not project.get("protocol_frozen_at"):
        try:
            preparation.freeze_protocol(project, actor=actor)
            project = _refresh(project_id)
            result = preparation.prepare_project(project, actor=actor)
        except preparation.ProtocolValidationError as exc:
            details = "；".join(
                f"{item.get('path')}: {item.get('message')}"
                for item in ((exc.validation or {}).get("errors") or [])[:6]
            )
            message = (
                f"研究准备未完成，协议暂时无法冻结：{details}。"
                "草稿与全部导入字段已保存；补齐可执行 Baseline/Evaluator 后可在项目页继续。"
            )
            _block_project(project_id, message)
            return _response(project, job, started=False, error=message)
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            _block_project(project_id, message)
            return _response(project, job, started=False, error=message)
        project = _refresh(project_id)
        if start and result.get("state") == "READY":
            try:
                _start_project(project, actor=actor)
            except ValueError as exc:
                return _response(project, job, started=False, error=str(exc))
            project = _refresh(project_id)
            return _response(project, job, started=project["state"] == "BASELINING")
        return _response(project, job, started=False, error=None if result.get("state") == "BLOCKED" else None)

    if start and project.get("state") == "READY":
        try:
            _start_project(project, actor=actor)
        except ValueError as exc:
            return _response(project, job, started=False, error=str(exc))
        project = _refresh(project_id)
        return _response(project, job, started=project["state"] == "BASELINING")
    return _response(project, job, started=False)