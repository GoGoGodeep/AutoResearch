from __future__ import annotations

import os
from typing import Any

import psutil
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..config import get_settings, now_iso
from ..db import get_conn, query_one
from ..events import audit
from ..security import (
    authenticate,
    create_session,
    create_user,
    login_limiter,
    resolve_session,
    revoke_session,
    verify_password,
    hash_password,
)
from .deps import client_ip, current_auth

router = APIRouter(prefix="/api", tags=["auth"])


class SetupBody(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=10, max_length=200)


class LoginBody(BaseModel):
    username: str
    password: str


class PasswordBody(BaseModel):
    current_password: str
    new_password: str = Field(min_length=10, max_length=200)


def _worker_online() -> bool:
    from .deps import worker_online

    return worker_online()


def _set_session_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        key=s.session_cookie,
        value=token,
        httponly=True,
        samesite="lax",
        secure=s.secure_cookie,
        max_age=s.session_ttl_hours * 3600,
        path="/",
    )


@router.get("/setup/status")
async def setup_status() -> dict[str, Any]:
    count = query_one("SELECT COUNT(*) AS n FROM users")["n"]
    return {
        "needs_setup": count == 0,
        "users": count,
        "worker_online": _worker_online(),
        "version": "0.1.0",
        "time": now_iso(),
    }


@router.post("/setup")
async def setup(body: SetupBody, request: Request, response: Response) -> dict[str, Any]:
    if query_one("SELECT COUNT(*) AS n FROM users")["n"] > 0:
        raise HTTPException(status_code=409, detail="setup already completed")
    try:
        user = create_user(body.username, body.password, "admin")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session = create_session(user["id"], client_ip(request), request.headers.get("user-agent"))
    _set_session_cookie(response, session["token"])
    audit("setup_admin", user["id"], "user", {"username": user["username"]}, client_ip(request))
    return {"authenticated": True, "user": user, "csrf": session["csrf"], "expires_at": session["expires_at"]}


@router.post("/auth/login")
async def login(body: LoginBody, request: Request, response: Response) -> dict[str, Any]:
    ip = client_ip(request)
    if not login_limiter().allow(ip):
        audit("login_rate_limited", None, "auth", {}, ip)
        raise HTTPException(status_code=429, detail="too many login attempts; retry in a minute")
    user = authenticate(body.username, body.password)
    if not user:
        audit("login_failed", None, "auth", {"username": body.username[:64]}, ip)
        raise HTTPException(status_code=401, detail="invalid username or password")
    session = create_session(user["id"], ip, request.headers.get("user-agent"))
    _set_session_cookie(response, session["token"])
    audit("login", user["id"], "auth", {}, ip)
    return {"authenticated": True, "user": user, "csrf": session["csrf"], "expires_at": session["expires_at"]}


@router.post("/auth/logout")
async def logout(request: Request, response: Response) -> dict[str, Any]:
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie)
    session = resolve_session(token)
    if session:
        csrf = request.headers.get(settings.csrf_header, "")
        if csrf == session["csrf_token"]:
            revoke_session(token)
            audit("logout", session["user_id"], "auth", {}, client_ip(request))
    response.delete_cookie(settings.session_cookie, path="/")
    return {"ok": True}


@router.get("/auth/me")
async def me(request: Request) -> dict[str, Any]:
    s = get_settings()
    session = resolve_session(request.cookies.get(s.session_cookie))
    users = query_one("SELECT COUNT(*) AS n FROM users")["n"]
    if not session:
        return {"authenticated": False, "needs_setup": users == 0, "worker_online": _worker_online()}
    return {
        "authenticated": True,
        "user": {"id": session["user_id"], "username": session["username"], "role": session["role"]},
        "csrf": session["csrf_token"],
        "expires_at": session["expires_at"],
        "worker_online": _worker_online(),
    }


@router.post("/auth/password")
async def change_password(body: PasswordBody, request: Request) -> dict[str, Any]:
    user = await current_auth(request)
    row = query_one("SELECT password_hash FROM users WHERE id=?", (user["user_id"],))
    if not row or not verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(status_code=400, detail="current password is incorrect")
    get_conn().execute(
        "UPDATE users SET password_hash=? WHERE id=?",
        (hash_password(body.new_password), user["user_id"]),
    )
    audit("password_changed", user["user_id"], "user", {}, client_ip(request))
    return {"ok": True}


@router.get("/auth/sessions")
async def sessions(request: Request) -> dict[str, Any]:
    user = await current_auth(request)
    rows = __import__("auto_research.db", fromlist=["query"]).query(
        "SELECT id,created_at,expires_at,ip,user_agent FROM sessions WHERE user_id=? ORDER BY created_at DESC",
        (user["user_id"],),
    )
    return {"sessions": rows}
