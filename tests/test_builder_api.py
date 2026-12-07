from __future__ import annotations

import json

from fastapi.testclient import TestClient

from auto_research.api.app import create_app
from auto_research.db import query_one
from auto_research.research.schema import default_protocol, default_resources
from auto_research.security import create_user


def _client_and_csrf():
    client = TestClient(create_app())
    status = client.get("/api/setup/status").json()
    if status["needs_setup"]:
        r = client.post("/api/setup", json={"username": "builderadmin", "password": "test-password-123"})
    else:
        r = client.post("/api/auth/login", json={"username": "builderadmin", "password": "test-password-123"})
        if r.status_code != 200:
            try:
                create_user("builderadmin", "test-password-123")
            except Exception:
                pass
            r = client.post("/api/auth/login", json={"username": "builderadmin", "password": "test-password-123"})
    assert r.status_code == 200, r.text
    return client, {"X-CSRF-Token": r.json()["csrf"]}


def _protocol(research_type: str = "algorithm_optimization"):
    protocol = default_protocol(research_type)
    protocol["definition"].update({
        "question": "Can controlled mutations improve the primary metric?",
        "objectives": ["Improve the primary metric by at least 0.01", "Respect all hard constraints"],
        "background": "API integration test for the research builder.",
    })
    protocol["research"]["hypotheses"] = [{
        "statement": "A controlled mutation improves the primary metric.",
        "rationale": "Baseline has measurable headroom.",
        "falsification": "Improvement is below threshold or not statistically supported.",
    }]
    protocol["research"]["routes"] = [{
        "name": "Single-variable mutation",
        "description": "Change one factor at a time.",
        "risk": "Overfitting the dev split",
    }]
    protocol["research"]["dataset"].update({"name": "synthetic_support_router_v1", "kind": "builtin"})
    protocol["research"]["baseline"].update({"name": "baseline_weighted_rules_v0", "kind": "builtin", "ref": "rule_router_v0"})
    return protocol, default_resources(research_type)


def _draft(client, headers, name: str, research_type: str = "algorithm_optimization", mode: str = "ai") -> str:
    r = client.post("/api/builder/drafts", json={"name": name, "research_type": research_type, "creation_mode": mode}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["builder"]["project"]["id"]


def test_natural_language_builder_end_to_end():
    client, headers = _client_and_csrf()
    pid = _draft(client, headers, "Builder E2E Test")
    protocol, resources = _protocol()
    r = client.patch(f"/api/builder/{pid}", json={"name": "Builder E2E Test", "protocol": protocol, "resources": resources}, headers=headers)
    assert r.status_code == 200, r.text
    # Deterministic plan is a real, labelled protocol draft (no model call, no fake citations).
    r = client.post(f"/api/builder/{pid}/planner", json={"mode": "deterministic", "instructions": "Prioritize latency"}, headers=headers)
    assert r.status_code == 200, r.text
    run = r.json()["run"]
    assert run["state"] == "completed", run
    assert run["plan"]["literature"] == []
    r = client.post(f"/api/builder/{pid}/planner/{run['id']}/apply", headers=headers)
    assert r.status_code == 200, r.text
    # Protocol validation and preflight before freeze.
    r = client.post(f"/api/builder/{pid}/validate", headers=headers)
    assert r.status_code == 200
    assert r.json()["validation"]["valid"], r.json()["validation"]["errors"]
    r = client.post(f"/api/builder/{pid}/preflight", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["report"]["passed"], r.json()["report"]["blocking"]
    # Freeze + prepare + preflight again, ending in READY.
    r = client.post(f"/api/builder/{pid}/finalize", headers=headers)
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["state"] == "READY", result["preflight"]["blocking"]
    assert result["preflight"]["passed"] is True
    project = query_one("SELECT * FROM projects WHERE id=?", (pid,))
    assert project["protocol_frozen_at"]
    assert project["protocol_hash"]
    assert project["creation_mode"] == "ai"
    # Formal start is gated and then enters the existing engine.
    r = client.post(f"/api/projects/{pid}/actions/start", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["project"]["state"] == "BASELINING"
    # Documents were generated and versioned.
    r = client.get(f"/api/projects/{pid}/documents", headers=headers)
    assert r.status_code == 200
    docs = {d["doc_type"] for d in r.json()["documents"]}
    assert {"research.yaml", "program.md", "evaluation_spec.yaml", "dataset_manifest.json",
            "baseline_spec.md", "resource_budget.yaml", "research_risks.md", "preflight_report.json"} <= docs
    # Existing legacy demo is untouched and still readable.
    demo = query_one("SELECT * FROM projects WHERE id='prj_demo_cpu'")
    if demo:
        assert demo["creation_mode"] == "legacy"
        assert demo["protocol_frozen_at"] is None


def test_preflight_gate_blocks_unverified_harness_and_preserves_draft():
    client, headers = _client_and_csrf()
    pid = _draft(client, headers, "Blocked Prompt Study", "prompt_agent_optimization", "expert")
    protocol, resources = _protocol("prompt_agent_optimization")
    protocol["research"]["evaluation"]["evaluator"]["kind"] = "hybrid"
    protocol["research"]["dataset"].update({"name": "prompt_task_suite", "kind": "synthetic", "generator": ""})
    protocol["research"]["baseline"].update({"name": "baseline_prompt_v0", "kind": "none"})
    # External/harness modes cannot pass preflight without a verified channel.
    r = client.patch(f"/api/builder/{pid}", json={"protocol": protocol, "resources": resources}, headers=headers)
    assert r.status_code == 200, r.text
    r = client.post(f"/api/builder/{pid}/finalize", headers=headers)
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["state"] == "BLOCKED"
    assert not result["preflight"]["passed"]
    project = query_one("SELECT * FROM projects WHERE id=?", (pid,))
    assert project["state"] == "BLOCKED"
    assert project["protocol_json"] and project["protocol_frozen_at"]
    r = client.post(f"/api/projects/{pid}/actions/start", headers=headers)
    assert r.status_code == 409
    # Draft/protocol data survives the block.
    r = client.get(f"/api/builder/{pid}", headers=headers)
    assert r.status_code == 200
    assert r.json()["builder"]["project"]["state"] == "BLOCKED"
    assert r.json()["builder"]["protocol"]["research"]["evaluation"]["evaluator"]["kind"] == "hybrid"


def test_program_md_import_creates_project_and_documents():
    client, headers = _client_and_csrf()
    pid = _draft(client, headers, "Import Test", "algorithm_optimization", "import")
    program = """---
name: Imported Support Router
research_type: algorithm_optimization
---
# Imported Support Router

## Objective
- Improve macro-F1 by 0.01.

## Research Question
Can keyword rules improve routing?

## Dataset
```yaml
name: synthetic_support_router_v1
kind: builtin
```

## Baseline
```yaml
name: baseline_weighted_rules_v0
kind: builtin
ref: rule_router_v0
```

## Evaluation
```yaml
mode: single
primary_metric: macro_f1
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

## Hypotheses
- Adding weights helps.

## Research Routes
- Controlled mutation.
"""
    body = {"files": [{"filename": "program.md", "content": program}]}
    r = client.post(f"/api/builder/{pid}/import/preview", json=body, headers=headers)
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["import"]["definition"]["name"] == "Imported Support Router"
    assert preview["import"]["summary"]["metrics"] == 1
    r = client.post(f"/api/builder/{pid}/import/apply", json=body, headers=headers)
    assert r.status_code == 200, r.text
    builder = r.json()["builder"]
    assert builder["project"]["name"] == "Imported Support Router"
    assert builder["project"]["state"] == "DESIGNING"
    assert any(d["doc_type"] == "source/program.md" for d in builder["documents"]["documents"])
    r = client.post(f"/api/builder/{pid}/finalize", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["result"]["state"] == "READY", r.json()["result"]["preflight"]["blocking"]


def test_structured_document_edit_syncs_to_protocol_and_frozen_is_readonly():
    client, headers = _client_and_csrf()
    pid = _draft(client, headers, "Document Sync Test")
    protocol, resources = _protocol()
    r = client.patch(f"/api/builder/{pid}", json={"protocol": protocol, "resources": resources}, headers=headers)
    assert r.status_code == 200, r.text
    docs = client.get(f"/api/projects/{pid}/documents", headers=headers).json()["documents"]
    # Documents are generated on demand; create an initial set via review/preflight-free freeze path is not needed.
    r = client.post(f"/api/builder/{pid}/preflight", headers=headers)
    assert r.status_code == 200
    # Editing a generated structured document updates protocol_json.
    r = client.get(f"/api/projects/{pid}/documents/detail?doc_type=research.yaml", headers=headers)
    assert r.status_code == 200, r.text
    content = r.json()["document"]["content"]
    parsed = __import__("yaml").safe_load(content)
    parsed["definition"]["question"] = "Updated through research.yaml?"
    r = client.put(f"/api/projects/{pid}/documents", json={
        "doc_type": "research.yaml",
        "content": __import__("yaml").safe_dump(parsed, allow_unicode=True, sort_keys=False),
    }, headers=headers)
    assert r.status_code == 200, r.text
    project = query_one("SELECT * FROM projects WHERE id=?", (pid,))
    assert json.loads(project["protocol_json"])["definition"]["question"] == "Updated through research.yaml?"
    # Freeze and verify documents become read-only.
    r = client.post(f"/api/builder/{pid}/finalize", headers=headers)
    assert r.status_code == 200, r.text
    r = client.put(f"/api/projects/{pid}/documents", json={"doc_type": "research.yaml", "content": content}, headers=headers)
    assert r.status_code == 409