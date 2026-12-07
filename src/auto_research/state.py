from __future__ import annotations

import sqlite3
from typing import Any

from .config import now_iso
from .events import emit_on

PROJECT_STATES = {
    "DRAFT", "SCOPING", "DESIGNING", "REVIEW_REQUIRED", "PREPARING", "VALIDATING",
    "READY", "BASELINING", "RUNNING", "PLANNING",
    "WAITING_FOR_AGENT", "IMPLEMENTING", "EXECUTING", "EVALUATING", "VERIFYING",
    "DECIDING", "RECORDING", "PAUSING", "PAUSED", "RESUMING", "RECONCILING",
    "WAITING_APPROVAL", "BLOCKED", "FINALIZING", "COMPLETED", "STOPPED", "FAILED",
    "CANCELLED",
}
TERMINAL_STATES = {"COMPLETED", "STOPPED", "FAILED", "CANCELLED"}
ACTIVE_STATES = {
    "SCOPING", "DESIGNING", "REVIEW_REQUIRED", "PREPARING", "VALIDATING",
    "READY", "BASELINING", "RUNNING", "PLANNING", "WAITING_FOR_AGENT", "IMPLEMENTING",
    "EXECUTING", "EVALUATING", "VERIFYING", "DECIDING", "RECORDING", "RESUMING",
    "RECONCILING", "PAUSING", "FINALIZING",
}

PROJECT_TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"SCOPING", "VALIDATING", "READY", "BLOCKED", "CANCELLED"},
    "SCOPING": {"DESIGNING", "REVIEW_REQUIRED", "DRAFT", "BLOCKED", "CANCELLED"},
    "DESIGNING": {"REVIEW_REQUIRED", "SCOPING", "BLOCKED", "CANCELLED"},
    "REVIEW_REQUIRED": {"PREPARING", "DESIGNING", "BLOCKED", "CANCELLED"},
    "PREPARING": {"VALIDATING", "READY", "BLOCKED", "FAILED", "CANCELLED"},
    "VALIDATING": {"READY", "PREPARING", "BLOCKED", "FAILED", "CANCELLED"},
    "READY": {"BASELINING", "PREPARING", "PAUSED", "STOPPED", "BLOCKED", "CANCELLED"},
    "BASELINING": {"RUNNING", "PAUSING", "BLOCKED", "FAILED", "RECONCILING", "CANCELLED"},
    "RUNNING": {"PLANNING", "PAUSING", "PAUSED", "FINALIZING", "VERIFYING", "STOPPED", "BLOCKED", "FAILED", "CANCELLED"},
    "PLANNING": {"IMPLEMENTING", "WAITING_FOR_AGENT", "RUNNING", "PAUSING", "BLOCKED", "FINALIZING", "CANCELLED"},
    "WAITING_FOR_AGENT": {"IMPLEMENTING", "RUNNING", "PAUSING", "BLOCKED", "FINALIZING", "CANCELLED"},
    "IMPLEMENTING": {"EXECUTING", "EVALUATING", "PAUSING", "BLOCKED", "FAILED", "RECONCILING", "CANCELLED"},
    "EXECUTING": {"EVALUATING", "PAUSING", "BLOCKED", "FAILED", "RECONCILING", "CANCELLED"},
    "EVALUATING": {"VERIFYING", "DECIDING", "PAUSING", "FAILED", "BLOCKED", "CANCELLED"},
    "VERIFYING": {"DECIDING", "COMPLETED", "PAUSING", "FAILED", "BLOCKED", "RUNNING", "CANCELLED"},
    "DECIDING": {"RECORDING", "PLANNING", "PAUSING", "FAILED", "CANCELLED"},
    "RECORDING": {"RUNNING", "PLANNING", "PAUSING", "FINALIZING", "BLOCKED", "CANCELLED"},
    "PAUSING": {"PAUSED", "STOPPED", "CANCELLED"},
    "PAUSED": {"RESUMING", "STOPPED", "RUNNING", "PREPARING", "CANCELLED"},
    "RESUMING": {"RUNNING", "BLOCKED", "FAILED", "CANCELLED"},
    "RECONCILING": {"RUNNING", "BLOCKED", "FAILED", "PAUSED", "CANCELLED"},
    "WAITING_APPROVAL": {"RUNNING", "BLOCKED", "STOPPED", "CANCELLED"},
    "BLOCKED": {"RUNNING", "READY", "RESUMING", "PREPARING", "STOPPED", "FAILED", "PAUSED", "CANCELLED"},
    "FINALIZING": {"COMPLETED", "FAILED", "STOPPED", "CANCELLED"},
    "COMPLETED": set(),
    "STOPPED": set(),
    "FAILED": set(),
    "CANCELLED": set(),
}

TASK_STATES = {
    "QUEUED", "WAITING_FOR_HARNESS", "CLAIMED", "RUNNING", "COMPLETED", "FAILED",
    "CANCELLED", "LEASED_EXPIRED", "NEEDS_REVIEW",
}
TASK_TRANSITIONS = {
    "QUEUED": {"WAITING_FOR_HARNESS", "CLAIMED", "CANCELLED", "FAILED"},
    "WAITING_FOR_HARNESS": {"CLAIMED", "CANCELLED", "FAILED", "NEEDS_REVIEW"},
    "CLAIMED": {"RUNNING", "FAILED", "CANCELLED", "LEASED_EXPIRED", "COMPLETED"},
    "RUNNING": {"COMPLETED", "FAILED", "CANCELLED", "LEASED_EXPIRED", "NEEDS_REVIEW"},
    "LEASED_EXPIRED": {"QUEUED", "NEEDS_REVIEW", "CANCELLED"},
    "NEEDS_REVIEW": {"COMPLETED", "FAILED", "CANCELLED", "QUEUED"},
    "COMPLETED": set(),
    "FAILED": set(),
    "CANCELLED": set(),
}

RUN_STATES = {"queued", "running", "completed", "failed", "timeout", "interrupted", "needs_review"}


def set_project_state(conn: sqlite3.Connection, project_id: str, new_state: str,
                      phase: str | None = None, reason: str | None = None) -> None:
    if new_state not in PROJECT_STATES:
        raise ValueError(f"unknown project state {new_state}")
    row = conn.execute("SELECT state, phase FROM projects WHERE id=?", (project_id,)).fetchone()
    if not row:
        raise KeyError(project_id)
    old = row["state"]
    force = new_state in {"PAUSING", "STOPPED", "CANCELLED"} and old not in TERMINAL_STATES
    if old != new_state and not force and new_state not in PROJECT_TRANSITIONS.get(old, set()):
        raise ValueError(f"illegal project transition {old} -> {new_state}")
    now = now_iso()
    conn.execute(
        "UPDATE projects SET state=?, phase=COALESCE(?,phase), updated_at=? WHERE id=?",
        (new_state, phase, now, project_id),
    )
    if old != new_state:
        emit_on(
            conn,
            f"PROJECT_{new_state}" if new_state in {"PAUSED", "COMPLETED", "STOPPED", "FAILED"} else "PROJECT_STATE_CHANGED",
            project_id=project_id,
            payload={"from": old, "to": new_state, "reason": reason or ""},
        )


def can_project(project: dict[str, Any], target: str) -> bool:
    return target in PROJECT_TRANSITIONS.get(project.get("state", ""), set())


