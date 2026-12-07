from __future__ import annotations

import ipaddress
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

import psutil
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ..config import get_settings
from ..db import init_db
from ..harness.discovery import discover_all
from .routes_auth import router as auth_router
from .routes_builder import router as builder_router
from .routes_import import router as import_router
from .routes_ops import router as ops_router
from .routes_projects import router as projects_router
from .routes_quickstart import router as quickstart_router
from ..bridge.http_bridge import router as bridge_router

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


def _local_ips() -> set[str]:
    ips: set[str] = set()
    try:
        for addrs in psutil.net_if_addrs().values():
            for a in addrs:
                if a.family.name == "AF_INET" and not a.address.startswith("127."):
                    ips.add(a.address)
    except Exception:
        pass
    return ips


def _allowed_hosts() -> set[str]:
    s = get_settings()
    hosts = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "testserver"}
    hosts.update(s.allowed_hosts)
    hosts.update(_local_ips())
    return hosts


def _host_allowed(host: str) -> bool:
    s = get_settings()
    if host in _allowed_hosts():
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if not s.lan_enabled:
        return False
    for cidr in s.allowed_lan_cidrs:
        try:
            if ip in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db()
        try:
            discover_all(store=True)
        except Exception:
            pass
        yield

    app = FastAPI(title="Auto Research Lab", version="0.1.0", docs_url="/api/docs",
openapi_url="/api/openapi.json", lifespan=lifespan)
    app.include_router(auth_router)
    app.include_router(projects_router)
    app.include_router(builder_router)
    app.include_router(import_router)
    app.include_router(quickstart_router)
    app.include_router(ops_router)
    app.include_router(bridge_router)

    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        host = request.url.hostname or ""
        if not _host_allowed(host):
            return JSONResponse({"detail": "host not allowed"}, status_code=400)
        if request.method in MUTATING:
            origin = request.headers.get("origin")
            if origin:
                try:
                    oh = urlparse(origin).hostname or ""
                except ValueError:
                    oh = ""
                if not _host_allowed(oh):
                    return JSONResponse({"detail": "origin not allowed"}, status_code=403)
            try:
                length = int(request.headers.get("content-length", "0"))
            except ValueError:
                length = 0
            if length > 4 * 1024 * 1024:
                return JSONResponse({"detail": "request too large"}, status_code=413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    if settings.web_dist.exists():
        assets = settings.web_dist / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse({"detail": "not found"}, status_code=404)
        dist = settings.web_dist.resolve()
        if settings.web_dist.exists():
            candidate = (settings.web_dist / full_path).resolve()
            if dist in candidate.parents and candidate.is_file():
                return FileResponse(candidate)
            index = settings.web_dist / "index.html"
            if index.exists():
                return FileResponse(index)
        return HTMLResponse(
            """<!doctype html><html><head><meta charset="utf-8"><title>Auto Research Lab</title></head>
            <body style="font-family:system-ui;background:#0b0f14;color:#e6edf3;padding:40px">
            <h1>Auto Research Lab API is running</h1>
            <p>Frontend is not built yet. Run <code>npm --prefix web install &amp;&amp; npm --prefix web run build</code>.</p>
            <p>Health: <a style="color:#5eead4" href="/api/health">/api/health</a></p>
            </body></html>""",
            status_code=200,
        )

    return app


app = create_app()

