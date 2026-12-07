from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from auto_research import db
from auto_research.api.app import create_app
from auto_research.bridge import service as bridge
from auto_research.cli import app as cli_app
from auto_research.research import quickstart as quickstart_service
from auto_research.security import create_user
from test_agent_first_import import _agent_spec, _ensure_provider

ORIGINAL = Path(r"C:\Users\Admin\Desktop\program.md")

RULE_MD = """---
name: Quickstart Rule Router
research_type: algorithm_optimization
---

# Quickstart Rule Router

## Research Question
Can keyword rules improve routing quality?

## Objective
- Improve macro-F1 by 0.01.

## Dataset

```yaml
name: synthetic_support_router_v1
kind: builtin
split: {dev: 1200, holdout: 500}
```

## Baseline

```yaml
name: baseline_weighted_rules_v0
kind: builtin
ref: rule_router_v0
```

## Evaluation

Evaluator：内置规则路由评估器。

```yaml
mode: single
primary_metric: macro_f1
direction: maximize
minimum_improvement: 0.01
metrics:
  - name: macro_f1
    description: macro F1
    unit: ratio
    range: [0, 1]
    direction: maximize
    role: primary
    weight: 1
    minimum_improvement: 0.01
    improvement_type: absolute
    hard_constraint: false
    statistical_method: paired_bootstrap
```

## Research Routes
- Controlled mutation.
"""


def _client_and_csrf():
    client = TestClient(create_app())
    status = client.get("/api/setup/status").json()
    if status["needs_setup"]:
        r = client.post("/api/setup", json={"username": "quickadmin", "password": "test-password-123"})
    else:
        r = client.post("/api/auth/login", json={"username": "quickadmin", "password": "test-password-123"})
    if r.status_code != 200:
        try:
            create_user("quickadmin", "test-password-123")
        except Exception:
            pass
        r = client.post("/api/auth/login", json={"username": "quickadmin", "password": "test-password-123"})
    assert r.status_code == 200, r.text
    return client, {"X-CSRF-Token": r.json()["csrf"]}


def test_quickstart_service_deterministic_to_baselining():
    result = quickstart_service.quickstart(
        [{"filename": "program.md", "content": RULE_MD}],
        mode="deterministic",
        start=True,
        actor=None,
    )
    assert result["started"] is True, result
    assert result["project_state"] == "BASELINING"
    assert result["summary"]["primary_metric"] == "macro_f1"
    assert result["readiness"]["preflight_passed"] is True
    assert not result["readiness"]["blocking"]


def test_quickstart_api_one_call():
    client, headers = _client_and_csrf()
    r = client.post(
        "/api/research/quickstart",
        json={
            "files": [{"filename": "program.md", "content": RULE_MD}],
            "mode": "deterministic",
            "start": True,
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    result = r.json()["quickstart"]
    assert result["started"] is True
    assert result["project_state"] == "BASELINING"
    assert result["summary"]["primary_metric"] == "macro_f1"


def test_quickstart_agent_first_requires_transfer():
    client, headers = _client_and_csrf()
    r = client.post(
        "/api/research/quickstart",
        json={
            "files": [{"filename": "program.md", "content": RULE_MD}],
            "mode": "agent_first",
            "allow_external_transfer": False,
        },
        headers=headers,
    )
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "allow_external_transfer" in (detail if isinstance(detail, str) else detail.get("message", ""))


def test_quickstart_cli_no_start():
    import tempfile

    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as handle:
        handle.write(RULE_MD)
        path = Path(handle.name)
    try:
        runner = CliRunner()
        result = runner.invoke(cli_app, [
            "research", str(path), "--mode", "deterministic", "--no-start", "--json",
        ])
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output)
        assert payload["project_state"] == "READY"
        assert payload["started"] is False
        assert payload["summary"]["primary_metric"] == "macro_f1"
    finally:
        path.unlink(missing_ok=True)


def test_quickstart_agent_first_original_program_md_resume():
    if not ORIGINAL.exists():
        pytest.skip("original program.md is not present on this machine")
    _ensure_provider()
    text = ORIGINAL.read_text(encoding="utf-8")
    spec = _agent_spec(text)
    result = quickstart_service.quickstart(
        [{"filename": "program.md", "content": text}],
        mode="agent_first",
        allow_external_transfer=True,
        provider="qwen_work",
        start=True,
        wait_seconds=0,
        actor=None,
    )
    assert result["waiting_for_agent"] is True
    task_id = result["readiness"]["task_id"]
    assert task_id
    claimed = bridge.claim_task("qwen_work", "test-worker", task_id)
    assert claimed["task"] and claimed["task"]["task_id"] == task_id
    lease_id = claimed["task"]["lease"]["lease_id"]
    bridge.submit_result(task_id, lease_id, {
        "task_id": task_id,
        "status": "completed",
        "summary": "quickstart acceptance fixture",
        "structured_result": {"spec": spec},
        "usage": {"estimated": True, "source": "test_fixture"},
    })
    resumed = quickstart_service.drive(
        result["project_id"], start=True, wait_seconds=30, actor=None,
    )
    assert resumed["started"] is False
    assert resumed["project_state"] in {"DESIGNING", "BLOCKED"}
    assert resumed["summary"]["primary_metric"] == "quality_score"
    assert resumed["summary"]["direction"] == "maximize"
    assert resumed["summary"]["dataset"]["split"] == {"dev": 72, "validation": 24, "holdout": 24}
    assert resumed["readiness"]["blocking"], resumed
    blockers = " ".join(
        f"{item.get('id')} {item.get('path')} {item.get('detail')}"
        for item in resumed["readiness"]["blocking"]
    )
    assert "preparation" in blockers or "dataset.integrity" in blockers
    assert "evaluator" in blockers or "baseline" in blockers or "dataset" in blockers