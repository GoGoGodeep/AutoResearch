from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..events import audit
from ..security import verify_api_token
from .mcp_tools import handle_rpc

router = APIRouter(prefix="/api/bridge", tags=["bridge"])


def _ident(request: Request) -> dict[str, Any] | None:
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else None
    return verify_api_token(token)


@router.post("/mcp")
async def mcp_http(request: Request):
    ident = _ident(request)
    if not ident:
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": "worker token required"}}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}, status_code=400)
    if isinstance(body, list):
        results = [handle_rpc(item, ident) for item in body]
        return JSONResponse([r for r in results if r is not None])
    result = handle_rpc(body, ident)
    if result is None:
        return JSONResponse({"ok": True}, status_code=202)
    return JSONResponse(result)


@router.get("/health")
async def bridge_health(request: Request) -> dict[str, Any]:
    ident = _ident(request)
    return {
        "ok": bool(ident),
        "provider": ident["worker_provider"] if ident else None,
        "transport": "streamable-http (JSON-RPC over POST)",
        "note": "MCP stdio is also available via `python -m auto_research.bridge.mcp_stdio`.",
    }