from __future__ import annotations

import json

from typer.testing import CliRunner

from auto_research import db
from auto_research.cli import app
from auto_research.bridge.service import create_task, import_result
from auto_research.harness.verification import apply_verification, verification_evidence


def _caps() -> dict:
    return {
        "mcp_pull": {"status": "unverified", "evidence": "not exercised"},
        "file_handoff": {"status": "unverified", "evidence": "not exercised"},
    }


def _project() -> dict:
    return db.query_one("SELECT * FROM projects LIMIT 1")


def test_mcp_roundtrip_marks_mcp_pull_verified():
    provider = "verify_mcp_provider"
    task = create_task(
        _project()["id"], role="worker_selftest", provider=provider, mode="manual",
        objective="verification test", test_nonce="nonce-verify-mcp",
    )
    result = {
        "task_id": task["task_id"],
        "status": "completed",
        "summary": "ok",
        "structured_result": {"nonce": "nonce-verify-mcp", "echo": "ok"},
    }
    imported = import_result(task["task_id"], result, source="mcp")
    assert imported["result"]["verification"]["passed"] is True

    caps = apply_verification(provider, _caps())
    assert caps["mcp_pull"]["status"] == "verified"
    assert caps["file_handoff"]["status"] == "unverified"
    evidence = verification_evidence(provider)
    assert any(e["capability"] == "mcp_pull" and e["task_id"] == task["task_id"] for e in evidence)


def test_file_roundtrip_marks_file_handoff_verified():
    provider = "verify_file_provider"
    task = create_task(
        _project()["id"], role="worker_selftest", provider=provider, mode="manual",
        objective="verification test", test_nonce="nonce-verify-file",
    )
    result = {
        "task_id": task["task_id"],
        "status": "completed",
        "summary": "ok",
        "structured_result": {"nonce": "nonce-verify-file", "echo": "ok"},
    }
    import_result(task["task_id"], result, source="file")

    caps = apply_verification(provider, _caps())
    assert caps["file_handoff"]["status"] == "verified"
    assert caps["mcp_pull"]["status"] == "unverified"


def test_roundtrip_without_nonce_does_not_verify():
    provider = "verify_nonce_provider"
    task = create_task(
        _project()["id"], role="worker_selftest", provider=provider, mode="manual",
        objective="verification test",
    )
    result = {
        "task_id": task["task_id"],
        "status": "completed",
        "summary": "ok",
        "structured_result": {"echo": "ok"},
    }
    import_result(task["task_id"], result, source="mcp")

    caps = apply_verification(provider, _caps())
    assert caps["mcp_pull"]["status"] == "unverified"


def test_cli_harness_test_persists_nonce():
    provider = "verify_cli_provider"
    runner = CliRunner()
    invoked = runner.invoke(app, ["harness", "test", "--provider", provider, "--mode", "manual"])
    assert invoked.exit_code == 0, invoked.output

    row = db.query_one(
        "SELECT envelope_json FROM agent_tasks WHERE assigned_worker_id=? ORDER BY created_at DESC LIMIT 1",
        (provider,),
    )
    assert row is not None
    envelope = json.loads(row["envelope_json"])
    assert envelope.get("test_nonce")
    assert f"nonce={envelope['test_nonce']}" in invoked.output