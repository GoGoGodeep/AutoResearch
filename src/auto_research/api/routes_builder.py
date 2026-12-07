"""Research Project Builder API: drafts, planner, import, protocol, documents.

All mutating endpoints are admin-only and CSRF protected.  Drafts are real
projects in DRAFT state, so an interrupted wizard resumes from the database.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import db
from ..config import new_id, now_iso
from ..events import audit, emit, emit_on
from ..harness.discovery import PRODUCTS, discover_all
from ..harness.verification import apply_verification
from ..research import documents, importer, planner, preparation
from ..research.evaluators import evaluator_registry
from ..research.lifecycle import advance_to, lifecycle_view
from ..research.preflight import latest_report, preflight_gate, run_preflight
from ..research.schema import (
    default_protocol,
    default_resources,
    normalize_protocol,
    normalize_resources,
    protocol_hash,
    validate_protocol,
)
from ..research.types import TYPE_ORDER, form_schema, templates, type_profile
from ..state import PROJECT_STATES
from .deps import admin_auth, client_ip, csrf_protect, current_auth, project_or_404

router = APIRouter(prefix="/api", tags=["builder"])

CREATION_MODES = {"ai", "expert", "import"}


def _error(detail: str, status: int = 400, **extra: Any) -> HTTPException:
    return HTTPException(status_code=status, detail={"message": detail, **extra})


def _project(pid: str) -> dict[str, Any]:
    return project_or_404(pid)


def _frozen(project: dict[str, Any]) -> bool:
    return bool(project.get("protocol_frozen_at"))


def _assert_editable(project: dict[str, Any]) -> None:
    if _frozen(project):
        raise _error("研究协议已冻结，不能修改；请创建新项目或新分支", 409)
    if project["state"] in {"COMPLETED", "STOPPED", "FAILED", "CANCELLED"}:
        raise _error(f"项目已终止（{project['state']}），不能修改", 409)


def _looks_designed(protocol: dict[str, Any]) -> bool:
    definition = protocol.get("definition") or {}
    research = protocol.get("research") or {}
    evaluation = research.get("evaluation") or {}
    return bool(
        definition.get("question")
        and definition.get("objectives")
        and (research.get("dataset") or {}).get("name")
        and evaluation.get("metrics")
        and research.get("hypotheses")
    )


def _advance_draft(conn: Any, project: dict[str, Any], protocol: dict[str, Any]) -> None:
    state = project["state"]
    try:
        if state == "DRAFT":
            advance_to(conn, project["id"], "SCOPING", phase="scoping", reason="draft edited")
        if project["state"] in {"DRAFT", "SCOPING"} and _looks_designed(protocol):
            advance_to(conn, project["id"], "DESIGNING", phase="protocol_drafted", reason="design complete")
    except ValueError:
        pass


def _run_view(run: dict[str, Any]) -> dict[str, Any]:
    request = run.get("request") or {}
    if isinstance(request, dict) and "prompt" in request:
        request = {k: v for k, v in request.items() if k != "prompt"}
    return {
        "id": run["id"],
        "provider": run.get("provider"),
        "mode": run.get("mode"),
        "state": run.get("state"),
        "task_id": run.get("task_id"),
        "error": run.get("error"),
        "created_at": run.get("created_at"),
        "updated_at": run.get("updated_at"),
        "request": request,
        "plan": run.get("plan") or {},
        "validation": run.get("validation") or {},
    }


def _harness_capabilities() -> list[dict[str, Any]]:
    rows = db.query("SELECT * FROM harness_workers ORDER BY display_name")
    out = []
    for row in rows:
        stored = db.json_load(row.get("capabilities_json"), {})
        caps = apply_verification(row["provider"], stored.get("capabilities", stored))
        out.append({
            "provider": row["provider"],
            "display_name": row["display_name"],
            "state": row["state"],
            "version": row.get("version"),
            "process_running": bool(row.get("process_running")),
            "verified_transports": planner.verified_transports(row["provider"]),
            "capabilities": caps,
            "modes": stored.get("modes") or [],
        })
    return out


def _capabilities_payload() -> dict[str, Any]:
    from .. import resources

    gpu = resources.gpu_sample()
    return {
        "harnesses": _harness_capabilities(),
        "gpu": gpu,
        "gpu_reserve_mib": 1024,
        "cpu_count": __import__("psutil").cpu_count(),
        "execution_profiles": ["cpu_only", "harness_intensive", "gpu_intensive"],
        "max_gpu_budget_mib": max(0, int((gpu.get("mem_total_mib") or 0) - (gpu.get("mem_used_mib") or 0) - 1024)) if gpu.get("available") else 0,
        "evaluators": evaluator_registry(),
    }


def _builder_view(project: dict[str, Any], *, include_documents: bool = True) -> dict[str, Any]:
    research_type = project.get("research_type") or "algorithm_optimization"
    protocol = normalize_protocol(db.json_load(project.get("protocol_json"), {}), research_type)
    resources_plan = normalize_resources(db.json_load(project.get("resources_json"), {}), research_type)
    validation = validate_protocol(protocol, resources_plan, research_type)
    docs = documents.documents_for_ui(project["id"]) if include_documents else {"documents": [], "canonical": [], "structured": []}
    preflight = db.json_load(project.get("preflight_json"), {}) or (latest_report(project["id"]) or {}).get("report") or {}
    return {
        "project": {
            "id": project["id"],
            "name": project["name"],
            "description": project["description"],
            "state": project["state"],
            "phase": project["phase"],
            "research_type": research_type,
            "creation_mode": project.get("creation_mode") or "legacy",
            "protocol_frozen_at": project.get("protocol_frozen_at"),
            "protocol_hash": project.get("protocol_hash"),
            "protocol_version": project.get("protocol_version") or 0,
            "workspace_ref": project.get("workspace_ref"),
            "error": project.get("error"),
            "created_at": project["created_at"],
            "updated_at": project["updated_at"],
        },
        "protocol": protocol,
        "resources": resources_plan,
        "validation": validation,
        "builder": db.json_load(project.get("builder_json"), {}),
        "planner_runs": [_run_view(r) for r in planner.list_runs(project["id"])],
        "documents": docs,
        "preflight": preflight,
        "lifecycle": lifecycle_view(project["state"]),
        "capabilities": _capabilities_payload(),
        "gate": dict(zip(("ok", "reason"), preflight_gate(project))),
    }


class DraftCreate(BaseModel):
    name: str = Field(default="未命名研究项目", min_length=1, max_length=120)
    research_type: str = "algorithm_optimization"
    creation_mode: Literal["ai", "expert", "import"] = "ai"


@router.get("/research/templates")
async def research_templates(request: Request) -> dict[str, Any]:
    await current_auth(request)
    return {
        "types": templates(),
        "type_order": TYPE_ORDER,
        "creation_modes": [
            {"key": "ai", "label": "AI 辅助", "description": "自然语言描述 → Planner 生成研究协议草案"},
            {"key": "expert", "label": "专家模式", "description": "手动配置目标、数据、基线、评估与预算"},
            {"key": "import", "label": "导入模式", "description": "导入 program.md / research.yaml / evaluation_spec.yaml / 仓库"},
        ],
        "evaluators": evaluator_registry(),
        "schema_version": "research_builder.v1",
    }


@router.get("/research/schema")
async def research_schema(request: Request, type: str = "algorithm_optimization") -> dict[str, Any]:
    await current_auth(request)
    if type not in TYPE_ORDER:
        raise _error(f"未知研究类型: {type}", 404)
    return {"schema": form_schema(type), "profile": type_profile(type), "defaults": {
        "protocol": default_protocol(type),
        "resources": default_resources(type),
    }}


@router.get("/research/capabilities")
async def research_capabilities(request: Request) -> dict[str, Any]:
    await current_auth(request)
    return _capabilities_payload()


@router.post("/builder/drafts")
async def create_draft(body: DraftCreate, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    if body.research_type not in TYPE_ORDER:
        raise _error(f"未知研究类型: {body.research_type}")
    pid = new_id("prj")
    bid = new_id("br")
    now = now_iso()
    protocol = default_protocol(body.research_type)
    protocol["definition"]["name"] = body.name.strip()
    protocol["provenance"]["planner"] = "not_generated"
    resources = default_resources(body.research_type)
    builder = {
        "schema": "research_builder.v1",
        "mode": body.creation_mode,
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
                pid, body.name.strip(), "", "DRAFT", "builder_draft", "{}", "{}", "{}", "{}", "{}", "{}",
                bid, user["user_id"], now, now, body.research_type, body.creation_mode,
                db.json_dump(protocol), db.json_dump(resources), "{}", db.json_dump(builder), 0,
                f"runs/workspaces/{pid}/repo",
            ),
        )
        conn.execute(
            "INSERT INTO branches(id,project_id,name,state,is_primary,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            (bid, pid, "primary", "active", 1, now, now),
        )
        emit_on(conn, "PROJECT_CREATED", project_id=pid, payload={
            "name": body.name, "builder": True, "creation_mode": body.creation_mode,
            "research_type": body.research_type,
        })
        emit_on(conn, "PROJECT_DRAFT", project_id=pid, payload={"step": 1, "mode": body.creation_mode})
    audit("project_draft_created", user["user_id"], pid, {"mode": body.creation_mode}, client_ip(request))
    return {"builder": _builder_view(_project(pid))}


@router.get("/builder/{pid}")
async def get_builder(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    return {"builder": _builder_view(_project(pid))}


class BuilderPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    research_type: str | None = None
    definition: dict[str, Any] | None = None
    protocol: dict[str, Any] | None = None
    resources: dict[str, Any] | None = None
    builder: dict[str, Any] | None = None
    creation_mode: Literal["ai", "expert", "import"] | None = None


@router.patch("/builder/{pid}")
async def patch_builder(pid: str, body: BuilderPatch, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = _project(pid)
    _assert_editable(project)
    research_type = body.research_type or project.get("research_type") or "algorithm_optimization"
    if research_type not in TYPE_ORDER:
        raise _error(f"未知研究类型: {research_type}")
    current_protocol = db.json_load(project.get("protocol_json"), {})
    protocol = normalize_protocol(body.protocol if body.protocol is not None else current_protocol, research_type)
    if body.definition is not None:
        protocol["definition"] = {**(protocol.get("definition") or {}), **body.definition}
    if body.name:
        protocol["definition"]["name"] = body.name.strip()
    resources_plan = normalize_resources(
        body.resources if body.resources is not None else db.json_load(project.get("resources_json"), {}),
        research_type,
    )
    builder = db.json_load(project.get("builder_json"), {})
    if body.builder is not None:
        builder.update(body.builder)
    builder["updated_at"] = now_iso()
    builder.setdefault("interactions", [])
    now = now_iso()
    with db.tx() as conn:
        conn.execute(
            "UPDATE projects SET name=?, description=?, research_type=?, protocol_json=?, resources_json=?, builder_json=?, updated_at=? WHERE id=?",
            (
                (body.name.strip() if body.name else project["name"]),
                (body.description if body.description is not None else project["description"])[:2000],
                research_type,
                db.json_dump(protocol),
                db.json_dump(resources_plan),
                db.json_dump(builder),
                now,
                pid,
            ),
        )
        _advance_draft(conn, project, protocol)
        emit_on(conn, "PROJECT_DRAFT_SAVED", project_id=pid, payload={"step": builder.get("step"), "state": project["state"]})
    audit("project_draft_saved", user["user_id"], pid, {"research_type": research_type}, client_ip(request))
    refreshed = _project(pid)
    try:
        documents.write_generated_documents(refreshed, source="draft", created_by=user["user_id"])
    except Exception:
        # Document generation must never lose a saved draft; the next save retries.
        pass
    return {"builder": _builder_view(_project(pid))}


@router.post("/builder/{pid}/validate")
async def validate_builder(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project = _project(pid)
    research_type = project.get("research_type") or "algorithm_optimization"
    validation = validate_protocol(
        db.json_load(project.get("protocol_json"), {}),
        db.json_load(project.get("resources_json"), {}),
        research_type,
    )
    return {
        "validation": validation,
        "protocol_hash": protocol_hash(validation["protocol"], validation["resources"]),
        "gate": dict(zip(("ok", "reason"), preflight_gate(project))),
    }


@router.post("/builder/{pid}/review")
async def submit_review(pid: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = _project(pid)
    _assert_editable(project)
    research_type = project.get("research_type") or "algorithm_optimization"
    validation = validate_protocol(
        db.json_load(project.get("protocol_json"), {}),
        db.json_load(project.get("resources_json"), {}),
        research_type,
    )
    if not validation["valid"]:
        raise _error("协议校验失败", 400, errors=validation["errors"], warnings=validation["warnings"])
    with db.tx() as conn:
        try:
            advance_to(conn, pid, "REVIEW_REQUIRED", phase="protocol_review", reason="submitted for review")
        except ValueError as exc:
            raise _error(str(exc), 409) from exc
        emit_on(conn, "PROTOCOL_REVIEW_SUBMITTED", project_id=pid, payload={
            "metrics": validation["summary"]["metrics"], "warnings": len(validation["warnings"]),
        })
    audit("protocol_review_submitted", user["user_id"], pid, {}, client_ip(request))
    return {"builder": _builder_view(_project(pid))}


class PlannerBody(BaseModel):
    mode: Literal["harness", "deterministic"] = "deterministic"
    provider: str | None = None
    instructions: str = ""


@router.post("/builder/{pid}/planner")
async def start_planner(pid: str, body: PlannerBody, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = _project(pid)
    _assert_editable(project)
    research_type = project.get("research_type") or "algorithm_optimization"
    definition = normalize_protocol(db.json_load(project.get("protocol_json"), {}), research_type)["definition"]
    if not str(definition.get("question") or "").strip():
        raise _error("请先填写研究问题，再生成研究方案")
    if project["state"] == "DRAFT":
        with db.tx() as conn:
            advance_to(conn, pid, "SCOPING", phase="scoping", reason="planner requested")
    try:
        run = planner.start_run(
            _project(pid), mode=body.mode, provider=body.provider,
            instructions=body.instructions, created_by=user["user_id"],
        )
    except ValueError as exc:
        raise _error(str(exc), 400) from exc
    audit("planner_started", user["user_id"], pid, {"mode": body.mode, "provider": body.provider}, client_ip(request))
    return {"run": _run_view(run), "builder": _builder_view(_project(pid), include_documents=False)}


@router.get("/builder/{pid}/planner")
async def list_planner_runs(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    _project(pid)
    return {"runs": [_run_view(r) for r in planner.list_runs(pid)]}


@router.get("/builder/{pid}/planner/{run_id}")
async def get_planner_run(pid: str, run_id: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    _project(pid)
    run = planner.get_run(pid, run_id)
    if not run:
        raise _error("Planner run 不存在", 404)
    return {"run": _run_view(run)}


@router.post("/builder/{pid}/planner/{run_id}/apply")
async def apply_planner_run(pid: str, run_id: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = _project(pid)
    _assert_editable(project)
    try:
        protocol = planner.apply_run(project, run_id)
    except KeyError as exc:
        raise _error(str(exc), 404) from exc
    except ValueError as exc:
        raise _error(str(exc), 409) from exc
    audit("planner_plan_applied", user["user_id"], pid, {"run_id": run_id}, client_ip(request))
    return {"protocol": protocol, "builder": _builder_view(_project(pid))}


class ImportFile(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(max_length=1_100_000)


class ImportPreview(BaseModel):
    files: list[ImportFile]
    repo_path: str | None = None
    research_type: str | None = None


@router.post("/builder/{pid}/import/preview")
async def preview_import(pid: str, body: ImportPreview, request: Request) -> dict[str, Any]:
    await current_auth(request)
    _project(pid)
    try:
        parsed = importer.analyze_import(
            [f.model_dump() for f in body.files], repo_path=body.repo_path,
            research_type=body.research_type,
        )
    except (ValueError, OSError) as exc:
        raise _error(str(exc), 400) from exc
    validation = validate_protocol(parsed["protocol"], parsed["resources"], parsed["research_type"])
    return {"import": parsed, "validation": validation}


class ImportApply(ImportPreview):
    apply_name: bool = True


@router.post("/builder/{pid}/import/apply")
async def apply_import(pid: str, body: ImportApply, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = _project(pid)
    _assert_editable(project)
    try:
        parsed = importer.analyze_import(
            [f.model_dump() for f in body.files], repo_path=body.repo_path,
            research_type=body.research_type,
        )
    except (ValueError, OSError) as exc:
        raise _error(str(exc), 400) from exc
    research_type = parsed["research_type"]
    protocol = parsed["protocol"]
    resources_plan = parsed["resources"]
    new_name = project["name"]
    if body.apply_name and parsed["definition"].get("name"):
        new_name = str(parsed["definition"]["name"])[:120]
    builder = db.json_load(project.get("builder_json"), {})
    builder.update({"mode": "import", "step": 2, "updated_at": now_iso()})
    builder.setdefault("interactions", [])
    builder["interactions"].append({
        "at": now_iso(), "kind": "import", "files": [f.filename for f in body.files],
        "conflicts": len(parsed["conflicts"]),
    })
    with db.tx() as conn:
        conn.execute(
            "UPDATE projects SET name=?, research_type=?, protocol_json=?, resources_json=?, builder_json=?, updated_at=? WHERE id=?",
            (new_name, research_type, db.json_dump(protocol), db.json_dump(resources_plan),
             db.json_dump(builder), now_iso(), pid),
        )
        for filename, content in [(f["filename"], f["content"]) for f in [x.model_dump() for x in body.files]]:
            documents.save_document_version(
                conn, pid, f"source/{filename}", content, source="import", created_by=user["user_id"]
            )
        conn.execute(
            "INSERT INTO import_jobs(id,project_id,source,filename,sha256,status,parsed_json,conflicts_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (new_id("imp"), pid, "files", ", ".join(f.filename for f in body.files)[:200], parsed["sha256"],
             "applied", db.json_dump({
                 "summary": parsed["summary"], "missing": parsed["missing"],
                 "warnings": parsed["warnings"], "repo": parsed["repo"],
             }), db.json_dump(parsed["conflicts"]), now_iso()),
        )
        from ..state import set_project_state

        try:
            advance_to(conn, pid, "DESIGNING", phase="imported_protocol", reason="import applied")
        except ValueError:
            pass
        emit_on(conn, "RESEARCH_IMPORTED", project_id=pid, payload={
            "files": [f.filename for f in body.files], "research_type": research_type,
            "conflicts": len(parsed["conflicts"]), "warnings": len(parsed["warnings"]),
        })
    audit("research_imported", user["user_id"], pid, {"files": [f.filename for f in body.files]}, client_ip(request))
    return {"import": parsed, "builder": _builder_view(_project(pid))}


@router.post("/builder/{pid}/preflight")
async def builder_preflight(pid: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = _project(pid)
    report = run_preflight(project, require_frozen=_frozen(project), actor=user["user_id"])
    audit("preflight_run", user["user_id"], pid, {"passed": report["passed"]}, client_ip(request))
    return {"report": report, "builder": _builder_view(_project(pid), include_documents=False)}


@router.post("/builder/{pid}/finalize")
async def finalize_builder(pid: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = _project(pid)
    _assert_editable(project) if not _frozen(project) else None
    try:
        if not _frozen(project):
            preparation.freeze_protocol(project, actor=user["user_id"])
            project = _project(pid)
        result = preparation.prepare_project(project, actor=user["user_id"])
    except preparation.ProtocolValidationError as exc:
        raise _error("协议校验失败，无法冻结", 400,
                     errors=exc.validation["errors"], warnings=exc.validation["warnings"]) from exc
    except preparation.LifecycleError as exc:
        raise _error(str(exc), 409) from exc
    except Exception as exc:
        raise _error(f"研究准备失败: {type(exc).__name__}: {exc}", 500) from exc
    audit("project_finalized", user["user_id"], pid, {
        "state": result["state"], "preflight": result["preflight"]["passed"],
    }, client_ip(request))
    return {"result": result, "builder": _builder_view(_project(pid))}


@router.get("/projects/{pid}/protocol")
async def project_protocol(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project = _project(pid)
    research_type = project.get("research_type") or "algorithm_optimization"
    protocol = normalize_protocol(db.json_load(project.get("protocol_json"), {}), research_type)
    resources_plan = normalize_resources(db.json_load(project.get("resources_json"), {}), research_type)
    validation = validate_protocol(protocol, resources_plan, research_type)
    versions = db.query(
        "SELECT id,version,state,hash,created_at,frozen_at FROM evaluator_protocols WHERE project_id=? ORDER BY version DESC",
        (pid,),
    )
    return {
        "project_id": pid,
        "research_type": research_type,
        "creation_mode": project.get("creation_mode"),
        "protocol": protocol,
        "resources": resources_plan,
        "validation": validation,
        "protocol_hash": project.get("protocol_hash"),
        "protocol_version": project.get("protocol_version"),
        "protocol_frozen_at": project.get("protocol_frozen_at"),
        "versions": versions,
        "preflight": db.json_load(project.get("preflight_json"), {}) or (latest_report(pid) or {}).get("report") or {},
        "documents": documents.documents_for_ui(pid),
        "planner_runs": [_run_view(r) for r in planner.list_runs(pid)],
        "lifecycle": lifecycle_view(project["state"]),
        "gate": dict(zip(("ok", "reason"), preflight_gate(project))),
    }


@router.get("/projects/{pid}/documents")
async def list_project_documents(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    _project(pid)
    return documents.documents_for_ui(pid)


@router.get("/projects/{pid}/documents/detail")
async def get_project_document(pid: str, request: Request, doc_type: str) -> dict[str, Any]:
    await current_auth(request)
    project = _project(pid)
    latest = documents.latest_document(pid, doc_type)
    if not latest:
        raise _error("文档不存在", 404)
    return {
        "document": latest,
        "versions": documents.document_versions(pid, doc_type),
        "editable": not bool(project.get("protocol_frozen_at")) and doc_type in documents.CANONICAL_DOCS and not doc_type.startswith("source/"),
        "structured": doc_type in documents.STRUCTURED_DOCS,
        "frozen": bool(project.get("protocol_frozen_at")),
    }


class DocumentSave(BaseModel):
    doc_type: str = Field(min_length=1, max_length=200)
    content: str = Field(max_length=2_000_000)


@router.put("/projects/{pid}/documents")
async def save_project_document(pid: str, body: DocumentSave, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = _project(pid)
    try:
        if body.doc_type in documents.STRUCTURED_DOCS:
            result = documents.sync_document(project, body.doc_type, body.content, created_by=user["user_id"])
        else:
            result = documents.save_narrative_document(project, body.doc_type, body.content, created_by=user["user_id"])
    except PermissionError as exc:
        raise _error(str(exc), 409) from exc
    except (ValueError, __import__("yaml").YAMLError, __import__("json").JSONDecodeError) as exc:
        raise _error(f"文档解析失败: {exc}", 400) from exc
    audit("research_document_saved", user["user_id"], pid, {"doc_type": body.doc_type}, client_ip(request))
    return {**result, "documents": documents.documents_for_ui(pid)}


@router.post("/projects/{pid}/preflight")
async def project_preflight(pid: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = _project(pid)
    if not _frozen(project):
        raise _error("协议尚未冻结，不能运行正式预检", 409)
    report = preparation.refresh_preflight(project, actor=user["user_id"])
    audit("preflight_rerun", user["user_id"], pid, {"passed": report["passed"]}, client_ip(request))
    return {"report": report, "project": _builder_view(_project(pid), include_documents=False)["project"]}