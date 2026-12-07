"""One-call research quickstart API."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..events import audit
from ..research import quickstart as quickstart_service
from .deps import admin_auth, client_ip, csrf_protect, project_or_404

router = APIRouter(prefix="/api", tags=["quickstart"])


def _error(detail: str, status: int = 400) -> HTTPException:
    return HTTPException(status_code=status, detail={"message": detail})


class QuickstartFile(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(max_length=1_100_000)


class QuickstartCreate(BaseModel):
    files: list[QuickstartFile] = Field(min_length=1, max_length=20)
    mode: Literal["deterministic", "agent_first"] = "deterministic"
    allow_external_transfer: bool = False
    provider: str | None = None
    start: bool = True
    wait_seconds: int = Field(default=0, ge=0, le=600)


class QuickstartResume(BaseModel):
    start: bool = True
    wait_seconds: int = Field(default=0, ge=0, le=600)


@router.post("/research/quickstart")
async def quickstart(body: QuickstartCreate, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    try:
        result = await run_in_threadpool(
            quickstart_service.quickstart,
            [item.model_dump() for item in body.files],
            mode=body.mode,
            allow_external_transfer=body.allow_external_transfer,
            provider=body.provider,
            start=body.start,
            wait_seconds=body.wait_seconds,
            actor=user["user_id"],
        )
    except ValueError as exc:
        raise _error(str(exc), 400) from exc
    audit("research_quickstart", user["user_id"], result.get("project_id"), {
        "mode": body.mode,
        "allow_external_transfer": body.allow_external_transfer,
        "start": body.start,
        "project_state": result.get("project_state"),
        "started": result.get("started"),
        "waiting_for_agent": result.get("waiting_for_agent"),
    }, client_ip(request))
    return {"quickstart": result}


@router.post("/research/{pid}/quickstart/resume")
async def resume_quickstart(pid: str, body: QuickstartResume, request: Request) -> dict[str, Any]:
    user = await admin_auth(request)
    await csrf_protect(request, user)
    project_or_404(pid)
    try:
        result = await run_in_threadpool(
            quickstart_service.drive,
            pid,
            start=body.start,
            wait_seconds=body.wait_seconds,
            actor=user["user_id"],
        )
    except ValueError as exc:
        raise _error(str(exc), 409) from exc
    audit("research_quickstart_resume", user["user_id"], pid, {
        "start": body.start,
        "project_state": result.get("project_state"),
        "started": result.get("started"),
        "waiting_for_agent": result.get("waiting_for_agent"),
    }, client_ip(request))
    return {"quickstart": result}