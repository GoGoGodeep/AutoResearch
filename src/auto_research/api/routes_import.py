"""Intelligent research-spec import API (V3).

The legacy /import/preview and /import/apply endpoints remain for compatibility;
this router is the stateful, reviewable import pipeline.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import db
from ..research import spec_import
from ..research.spec_import import service as import_service
from ..research.spec_import.semantic import semantic_status
from .deps import admin_auth, client_ip, csrf_protect, current_auth, project_or_404
from ..events import audit

router = APIRouter(prefix="/api", tags=["spec-import"])


def _error(detail: str, status: int = 400, **extra: Any) -> HTTPException:
    return HTTPException(status_code=status, detail={"message": detail, **extra})


def _job_or_404(pid: str, job_id: str) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM import_spec_jobs WHERE id=? AND project_id=?", (job_id, pid))
    if not row:
        raise _error("导入任务不存在", 404)
    return dict(row)


class ImportSpecFile(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(max_length=1_100_000)


class ImportSpecCreate(BaseModel):
    files: list[ImportSpecFile] = Field(min_length=1, max_length=20)
    allow_external_transfer: bool = False
    provider: str | None = None
    mode: Literal["deterministic", "agent_first"] = "deterministic"


class FieldDecision(BaseModel):
    path: str = Field(min_length=1, max_length=300)
    action: Literal["accept", "reject", "reset", "edit"]
    value: Any = None


class FieldDecisions(BaseModel):
    decisions: list[FieldDecision] = Field(min_length=1, max_length=100)


class RetrySemantic(BaseModel):
    allow_external_transfer: bool = False
    provider: str | None = None


@router.get("/research/semantic-status")
async def get_semantic_status(request: Request) -> dict[str, Any]:
    await current_auth(request)
    return semantic_status()


@router.get("/builder/{pid}/spec-import")
async def list_imports(pid: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project_or_404(pid)
    return {"jobs": spec_import.list_jobs(pid)}


@router.post("/builder/{pid}/spec-import")
async def create_import(
    pid: str, body: ImportSpecCreate, request: Request, sync: bool = False,
) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = project_or_404(pid)
    try:
        job = import_service.create_job(
            project,
            [f.model_dump() for f in body.files],
            allow_external_transfer=body.allow_external_transfer,
            provider=body.provider,
            mode=body.mode,
            actor=user["user_id"],
            run_async=not sync,
        )
    except ValueError as exc:
        raise _error(str(exc), 400) from exc
    audit("import_spec_created", user["user_id"], pid, {
        "job_id": job.get("id"), "files": [f.filename for f in body.files],
        "allow_external_transfer": body.allow_external_transfer,
        "mode": body.mode,
    }, client_ip(request))
    return {"job": job}


@router.get("/builder/{pid}/spec-import/{job_id}")
async def get_import(pid: str, job_id: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project_or_404(pid)
    job = spec_import.get_job(job_id)
    if not job or job["project_id"] != pid:
        raise _error("导入任务不存在", 404)
    return {"job": job}


@router.get("/builder/{pid}/spec-import/{job_id}/diff")
async def get_import_diff(pid: str, job_id: str, request: Request) -> dict[str, Any]:
    await current_auth(request)
    project_or_404(pid)
    row = _job_or_404(pid, job_id)
    return {
        "diff": db.json_load(row.get("diff_json"), {}) or {},
        "version": row.get("version"),
        "state": row.get("state"),
    }


@router.patch("/builder/{pid}/spec-import/{job_id}/fields")
async def patch_import_fields(
    pid: str, job_id: str, body: FieldDecisions, request: Request,
) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project_or_404(pid)
    _job_or_404(pid, job_id)
    try:
        job = import_service.patch_decisions(pid, job_id, [d.model_dump() for d in body.decisions], user["user_id"])
    except ValueError as exc:
        raise _error(str(exc), 409) from exc
    audit("import_spec_field_reviewed", user["user_id"], pid, {
        "job_id": job_id, "decisions": [d.model_dump() for d in body.decisions],
    }, client_ip(request))
    return {"job": job}


@router.post("/builder/{pid}/spec-import/{job_id}/retry-semantic")
async def retry_import_semantic(
    pid: str, job_id: str, body: RetrySemantic, request: Request,
) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project_or_404(pid)
    _job_or_404(pid, job_id)
    try:
        job = import_service.retry_semantic(
            pid, job_id, allow_external_transfer=body.allow_external_transfer,
            provider=body.provider, actor=user["user_id"],
        )
    except ValueError as exc:
        raise _error(str(exc), 409) from exc
    audit("import_spec_semantic_requested", user["user_id"], pid, {
        "job_id": job_id, "allow_external_transfer": body.allow_external_transfer,
        "provider": body.provider,
    }, client_ip(request))
    return {"job": job}


@router.post("/builder/{pid}/spec-import/{job_id}/reparse")
async def reparse_import(pid: str, job_id: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = project_or_404(pid)
    row = _job_or_404(pid, job_id)
    source = db.json_load(row.get("source_json"), {}) or {}
    files = source.get("documents") or []
    if not files:
        raise _error("源文档不存在，无法重新解析", 409)
    try:
        job = import_service.create_job(
            project, files,
            allow_external_transfer=bool(source.get("allow_external_transfer")),
            provider=source.get("provider"),
            mode=source.get("mode") or "deterministic",
            actor=user["user_id"], run_async=True,
        )
    except ValueError as exc:
        raise _error(str(exc), 400) from exc
    audit("import_spec_reparsed", user["user_id"], pid, {
        "job_id": job_id, "new_job_id": job.get("id"),
    }, client_ip(request))
    return {"job": job}


@router.post("/builder/{pid}/spec-import/{job_id}/cancel")
async def cancel_import(pid: str, job_id: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project_or_404(pid)
    _job_or_404(pid, job_id)
    try:
        job = import_service.cancel_job(pid, job_id, user["user_id"])
    except ValueError as exc:
        raise _error(str(exc), 409) from exc
    audit("import_spec_cancelled", user["user_id"], pid, {"job_id": job_id}, client_ip(request))
    return {"job": job}


@router.post("/builder/{pid}/spec-import/{job_id}/confirm")
async def confirm_import(pid: str, job_id: str, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project = project_or_404(pid)
    _job_or_404(pid, job_id)
    try:
        job = import_service.confirm_job(project, job_id, actor=user["user_id"])
    except PermissionError as exc:
        raise _error(str(exc), 409) from exc
    except ValueError as exc:
        raise _error(str(exc), 409) from exc
    audit("import_spec_confirmed", user["user_id"], pid, {
        "job_id": job_id, "version": job.get("version"),
        "research_type": (job.get("parsed") or {}).get("research_type"),
    }, client_ip(request))
    from .routes_builder import _builder_view

    return {"job": job, "builder": _builder_view(project_or_404(pid))}


@router.get("/builder/{pid}/spec-import/{job_id}/export")
async def export_import(
    pid: str, job_id: str, request: Request, format: str = "json",
) -> Response:
    await current_auth(request)
    project_or_404(pid)
    _job_or_404(pid, job_id)
    try:
        content, media_type = import_service.export_job(job_id, format)
    except KeyError as exc:
        raise _error("导入任务不存在", 404) from exc
    suffix = "yaml" if format.lower() in {"yaml", "yml"} else "json"
    return Response(
        content=content.encode("utf-8"), media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="research_spec_{job_id}.{suffix}"'},
    )