"""Verification evidence for desktop harness capabilities.

Discovery is intentionally conservative: install/version/process facts are
observed directly, while execution capabilities stay unverified until a real
worker round-trip completes. This module overlays the latter from completed
``worker_selftest`` tasks whose nonce was verified by the trusted importer.

Only task state, event source and the test nonce are read. No client
credentials or auth databases are touched.
"""
from __future__ import annotations

from typing import Any

from .. import db
from ..config import now_iso

_SOURCE_TO_CAPABILITY = {
    "mcp": "mcp_pull",
    "file": "file_handoff",
}


def verification_evidence(provider: str) -> list[dict[str, Any]]:
    """Return the latest passing round-trip evidence per transport.

    A task counts only when:
    - it is a completed ``worker_selftest`` assigned to this provider;
    - the stored result has ``verification.passed == True``;
    - its completion event source is ``mcp`` or ``file``.
    """
    try:
        rows = db.query(
            """SELECT t.id, t.updated_at, t.result_json, e.payload_json
               FROM agent_tasks t
               JOIN events e ON e.task_id=t.id AND e.type='AGENT_TASK_COMPLETED'
               WHERE t.assigned_worker_id=? AND t.role='worker_selftest' AND t.state='COMPLETED'
               ORDER BY t.updated_at DESC, e.seq DESC""",
            (provider,),
        )
    except Exception:
        # Registry generation can run before a database exists; leave
        # capabilities unverified rather than failing discovery.
        return []

    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        result = db.json_load(row.get("result_json"), {})
        verification = result.get("verification") or {}
        if not verification.get("passed"):
            continue
        payload = db.json_load(row.get("payload_json"), {})
        source = str(payload.get("source") or "")
        capability = _SOURCE_TO_CAPABILITY.get(source)
        if not capability or capability in found:
            continue
        found[capability] = {
            "capability": capability,
            "source": source,
            "task_id": row.get("id"),
            "nonce": verification.get("observed"),
            "completed_at": row.get("updated_at"),
        }
    return list(found.values())


def apply_verification(provider: str, capabilities: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``capabilities`` with verified round-trips overlaid."""
    out = dict(capabilities or {})
    for evidence in verification_evidence(provider):
        out[evidence["capability"]] = {
            "status": "verified",
            "evidence": (
                f"{evidence['source']} round-trip {evidence['task_id']} "
                f"nonce matched at {evidence['completed_at']}"
            ),
            "note": "",
            "checked_at": now_iso(),
        }
    return out