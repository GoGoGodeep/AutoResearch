from __future__ import annotations

import json
import sqlite3
from typing import Any

from .config import new_id, now_iso
from .db import get_conn, json_dump, query, tx


def emit_on(
    conn: sqlite3.Connection,
    type_: str,
    project_id: str | None = None,
    task_id: str | None = None,
    severity: str = "info",
    payload: dict[str, Any] | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO events(event_id,ts,project_id,task_id,type,severity,payload_json) VALUES(?,?,?,?,?,?,?)",
        (new_id("evt"), now_iso(), project_id, task_id, type_, severity, json_dump(payload or {})),
    )
    return int(cur.lastrowid)


def emit(
    type_: str,
    project_id: str | None = None,
    task_id: str | None = None,
    severity: str = "info",
    payload: dict[str, Any] | None = None,
) -> int:
    with tx() as conn:
        return emit_on(conn, type_, project_id, task_id, severity, payload)


def recent_events(project_id: str | None = None, since: int = 0, limit: int = 100) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 500))
    if project_id:
        rows = query(
            "SELECT * FROM events WHERE project_id=? AND seq>? ORDER BY seq ASC LIMIT ?",
            (project_id, since, limit),
        )
    else:
        rows = query("SELECT * FROM events WHERE seq>? ORDER BY seq ASC LIMIT ?", (since, limit))
    for r in rows:
        try:
            r["payload"] = json.loads(r.pop("payload_json") or "{}")
        except json.JSONDecodeError:
            r["payload"] = {}
    return rows


def audit(action: str, user_id: str | None = None, target: str | None = None,
          detail: dict[str, Any] | None = None, ip: str | None = None) -> None:
    conn = get_conn()
    conn.execute(
        "INSERT INTO audit_log(ts,user_id,action,target,detail_json,ip) VALUES(?,?,?,?,?,?)",
        (now_iso(), user_id, action, target, json_dump(detail or {}), ip),
    )