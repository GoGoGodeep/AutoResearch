from __future__ import annotations

from typing import Any

import psutil
from fastapi import HTTPException, Request

from ..config import get_settings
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
    from ..db import query_one

    p = query_one("SELECT * FROM projects WHERE id=?", (pid,))
    if not p:
        raise HTTPException(status_code=404, detail="project not found")
    return p


def worker_online() -> bool:
    from ..db import get_meta

    pid = get_meta("worker_pid")
    if not pid:
        return False
    try:
        proc = psutil.Process(int(pid))
        if not proc.is_running():
            return False
        cmdline = " ".join(proc.cmdline())
        return "auto_research.worker_main" in cmdline
    except (ValueError, psutil.Error):
        return False
