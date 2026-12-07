from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from auto_research import db
from auto_research.api.app import create_app
from auto_research.bridge import service as bridge
from auto_research.config import now_iso
from auto_research.research.spec_import.consistency import check_candidates
from auto_research.research.spec_import.extract import extract_all
from auto_research.research.spec_import.merge import merge_candidates
from auto_research.research.spec_import.provenance import PRIORITY_EXPLICIT, PRIORITY_INFERRED, Candidate
from auto_research.research.spec_import.semantic import parse_semantic_result
from auto_research.research.spec_import.structure import parse_markdown
from auto_research.research.spec_import.validate import validate_import
from auto_research.security import create_user

ORIGINAL = Path(r"C:\Users\Admin\Desktop\program.md")


def _client_and_csrf():
    client = TestClient(create_app())
    status = client.get("/api/setup/status").json()
    if status["needs_setup"]:
        r = client.post("/api/setup", json={"username": "agentadmin", "password": "test-password-123"})
    else:
        r = client.post("/api/auth/login", json={"username": "agentadmin", "password": "test-password-123"})
    if r.status_code != 200:
        try:
            create_user("agentadmin", "test-password-123")
        except Exception:
            pass
        r = client.post("/api/auth/login", json={"username": "agentadmin", "password": "test-password-123"})
    assert r.status_code == 200, r.text
    return client, {"X-CSRF-Token": r.json()["csrf"]}


def _draft(client, headers, name: str) -> str:
    r = client.post(
        "/api/builder/drafts",
        json={"name": name, "research_type": "algorithm_optimization", "creation_mode": "import"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r.json()["builder"]["project"]["id"]


def _ensure_provider():
    with db.tx() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO harness_workers(id,provider,display_name,mode,state,updated_at) VALUES(?,?,?,?,?,?)",
            ("hw_agent_first_test", "qwen_work", "千问工作", "discover", "running", now_iso()),
        )
        conn.execute(
            "UPDATE harness_workers SET capabilities_json=?, updated_at=? WHERE provider=?",
            (
                db.json_dump({"capabilities": {
                    "mcp_pull": {"status": "verified"},
                    "file_handoff": {"status": "verified"},
                }}),
                now_iso(),
                "qwen_work",
            ),
        )


def _find_line(lines: list[str], contains: str) -> str:
    for line in lines:
        if contains in line:
            return line.strip()
    raise AssertionError(f"line not found: {contains}")


def _agent_spec(text: str) -> dict:
    lines = text.splitlines()
    question = _find_line(lines, "研究问题：")
    research_type = _find_line(lines, "研究类型：算法优化")
    title = lines[0].lstrip("# ").strip()
    background = _find_line(lines, "本任务用于验收")
    objective = _find_line(lines, "研究目标为较 Baseline")
    dataset = _find_line(lines, "构建可复现的合成 Benchmark")
    baseline = _find_line(lines, "实现并验证 Greedy Baseline")
    evaluator = _find_line(lines, "实现独立确定性 Evaluator")
    metric_line = _find_line(lines, "主指标 quality_score")
    direction_line = _find_line(lines, "优化方向：maximize")
    budget = _find_line(lines, "正式候选实验最多 12 次")
    timeout = _find_line(lines, "最大并行研究分支 2")
    stagnation = _find_line(lines, "连续 4 轮没有有效改进")
    harness = _find_line(lines, "模型能力来自已验证的 WorkBuddy")
    gpu = _find_line(lines, "本任务 GPU 并发为 0")
    evaluate_py = _find_line(lines, "evaluate.py")

    start = next(i for i, line in enumerate(lines) if "七个分项均归一化到 0–100" in line)
    end = next(i for i, line in enumerate(lines) if "主指标 quality_score" in line)
    metrics_quote = "\n".join(lines[start:end + 1])

    weights = {
        "semantic_relevance": (0.25, "Semantic Relevance"),
        "narrative_coherence": (0.20, "Narrative Coherence"),
        "visual_quality": (0.15, "Visual Quality"),
        "content_coverage": (0.15, "Content Coverage"),
        "diversity": (0.10, "Diversity"),
        "transition_quality": (0.10, "Transition Quality"),
        "duration_accuracy": (0.05, "Duration Accuracy"),
    }
    metrics = [{
        "name": "quality_score", "description": "综合质量评分", "unit": "score",
        "range": [0, 100], "direction": "maximize", "role": "primary", "weight": 1.0,
        "minimum_improvement": 0.5, "improvement_type": "absolute",
        "hard_constraint": False, "statistical_method": "paired_bootstrap",
    }]
    for name, (weight, label) in weights.items():
        metrics.append({
            "name": name, "description": label, "unit": "score",
            "range": [0, 100], "direction": "maximize", "role": "secondary",
            "weight": weight, "minimum_improvement": 0.0, "improvement_type": "absolute",
            "hard_constraint": False, "statistical_method": "paired_bootstrap",
        })

    fields = [
        ("definition.research_type", research_type),
        ("definition.name", title),
        ("definition.question", question),
        ("definition.background", background),
        ("definition.objectives", objective),
        ("research.dataset.name", dataset),
        ("research.dataset.kind", dataset),
        ("research.dataset.size", dataset),
        ("research.dataset.split", dataset),
        ("research.baseline.name", baseline),
        ("research.baseline.kind", baseline),
        ("research.evaluation.evaluator.kind", evaluator),
        ("research.evaluation.evaluator.command", evaluate_py),
        ("research.evaluation.metrics", metrics_quote),
        ("research.optimization.primary_metric", metric_line),
        ("research.optimization.direction", direction_line),
        ("research.optimization.minimum_improvement", direction_line),
        ("resources.experiment_budget", budget),
        ("resources.wall_time_hours", budget),
        ("resources.preparation_budget", budget),
        ("resources.per_experiment_timeout_s", timeout),
        ("resources.max_research_branches", timeout),
        ("resources.no_progress_threshold", stagnation),
        ("resources.harnesses", harness),
        ("resources.gpu_concurrency", gpu),
    ]

    return {
        "research_type": "algorithm_optimization",
        "definition": {
            "name": title,
            "question": question.split("：", 1)[-1],
            "background": background,
            "objectives": ["较 Baseline 提升至少 5 分（绝对值）"],
        },
        "dataset": {
            "name": "合成 Benchmark", "kind": "synthetic", "size": 120,
            "split": {"dev": 72, "validation": 24, "holdout": 24},
        },
        "baseline": {"name": "Greedy Baseline", "kind": "script", "description": baseline},
        "evaluation": {
            "evaluator": {
                "kind": "command.custom", "path": "evaluate.py",
                "command": "python evaluator/evaluate.py",
            },
            "mode": "single",
            "metrics": metrics,
            "primary_metric": "quality_score",
            "direction": "maximize",
            "minimum_improvement": 0.5,
            "improvement_type": "absolute",
        },
        "resources": {
            "experiment_budget": 12, "wall_time_hours": 1, "preparation_minutes": 30,
            "max_research_branches": 2, "gpu_concurrency": 0, "gpu_budget_mib": 0,
            "per_experiment_timeout_s": 180, "no_progress_threshold": 4,
            "harnesses": ["workbuddy", "qwen_work", "doubao_work"],
        },
        "fields": [
            {"path": path, "source_text": quote, "confidence": "high", "reason": "acceptance fixture"}
            for path, quote in fields
        ],
    }


def test_source_consistency_drops_misread_scientific_values():
    if not ORIGINAL.exists():
        pytest.skip("original program.md is not present on this machine")
    text = ORIGINAL.read_text(encoding="utf-8")
    doc = parse_markdown(text, "program.md")
    candidates, _ = extract_all(doc)
    kept, issues = check_candidates(candidates, doc)
    dropped = {item["path"] for item in issues if item["dropped"]}
    # The repaired extractor grounds these values in the original text, so they
    # are kept instead of being dropped and falling back to template defaults.
    assert "research.evaluation.primary_metric" not in dropped
    assert "research.evaluation.optimization_direction" not in dropped
    assert all(
        item.value != "m_0" for item in kept
        if item.path == "research.evaluation.primary_metric"
    )
    assert all(
        item.value != "minimize" for item in kept
        if item.path == "research.evaluation.optimization_direction"
    )

    merged = merge_candidates(kept, "algorithm_optimization")
    optimization = merged["protocol"]["research"]["optimization"]
    assert optimization["primary_metric"] == "quality_score"
    assert optimization["direction"] == "maximize"
    assert optimization["minimum_improvement"] == 0.5

    # The guard still works: an explicit scientific value that cannot be found
    # in the cited source text is dropped, never presented as extracted.
    fabricated = [
        Candidate(
            path="research.evaluation.primary_metric", value="m_0",
            source_type="EXPLICIT", source_text="主指标 quality_score：综合评分。",
            source_line_range=(51, 51), priority=PRIORITY_EXPLICIT,
        ),
        Candidate(
            path="research.evaluation.optimization_direction", value="minimize",
            source_type="EXPLICIT", source_text="优化方向：maximize。",
            source_line_range=(57, 57), priority=PRIORITY_EXPLICIT,
        ),
    ]
    guarded, guard_issues = check_candidates(fabricated, doc)
    guarded_dropped = {item["path"] for item in guard_issues if item["dropped"]}
    assert {"research.evaluation.primary_metric",
            "research.evaluation.optimization_direction"} <= guarded_dropped
    assert not [item for item in guarded
                if item.path in {"research.evaluation.primary_metric",
                                 "research.evaluation.optimization_direction"}]


def test_scientific_conflict_is_hard_error_and_user_decision_resolves_it():
    maximize = Candidate(
        path="research.evaluation.optimization_direction", value="maximize",
        source_type="EXPLICIT", source_text="优化方向：maximize",
        priority=PRIORITY_EXPLICIT,
    )
    minimize = Candidate(
        path="research.evaluation.optimization_direction", value="minimize",
        source_type="INFERRED", source_text="越低越好：minimize",
        priority=PRIORITY_INFERRED,
    )
    merged = merge_candidates([maximize, minimize], "algorithm_optimization")
    conflict = next(item for item in merged["conflicts"] if item["path"] == "research.optimization.direction")
    assert conflict["scientific"] is True
    validation = validate_import(
        merged["protocol"], merged["resources"], "algorithm_optimization",
        conflicts=merged["conflicts"],
    )
    assert any(
        issue["code"] == "field_conflict" and issue["path"] == "research.optimization.direction"
        for issue in validation["errors"]
    )
    resolved = merge_candidates(
        [maximize, minimize], "algorithm_optimization",
        decisions={"research.evaluation.optimization_direction": {"action": "edit", "value": "maximize"}},
    )
    assert not [
        item for item in resolved["conflicts"]
        if item["path"] == "research.optimization.direction"
    ]


def test_command_custom_evaluator_replaces_rule_router_defaults():
    kind = Candidate(
        path="research.evaluation.evaluator.kind", value="command.custom",
        source_type="INFERRED", source_text="实现独立确定性 Evaluator",
        priority=PRIORITY_INFERRED,
    )
    merged = merge_candidates([kind], "algorithm_optimization")
    evaluator = merged["protocol"]["research"]["evaluation"]["evaluator"]
    assert evaluator["kind"] == "command.custom"
    assert evaluator["profile"] == "research_evaluator_v1"
    assert "命令" in evaluator["notes"]
    assert "规则路由" not in evaluator["notes"]


def test_grounded_primary_metric_keeps_agent_metric_table():
    table = [
        {"name": "quality_score", "description": "综合质量评分", "range": [0, 100],
         "direction": "maximize", "role": "primary", "weight": 1.0,
         "minimum_improvement": 0.5, "improvement_type": "absolute"},
        {"name": "semantic_relevance", "range": [0, 100], "direction": "maximize",
         "role": "secondary", "weight": 0.6},
        {"name": "duration_accuracy", "range": [0, 100], "direction": "maximize",
         "role": "secondary", "weight": 0.4},
    ]
    table_quote = (
        "七个分项均归一化到 0–100。\n\n"
        "| 分项 | 权重 |\n| --- | ---: |\n"
        "| Semantic Relevance | 60% |\n| Duration Accuracy | 40% |"
    )
    primary_quote = "主指标 quality_score：所有已知可行样本的综合评分算术平均值。"
    doc = parse_markdown("# T\n\n" + table_quote + "\n\n" + primary_quote, "program.md")
    aggregate = Candidate(
        path="research.evaluation.metrics", value=table,
        source_type="INFERRED", source_text=table_quote, priority=PRIORITY_INFERRED,
    )
    primary = Candidate(
        path="research.optimization.primary_metric", value="quality_score",
        source_type="INFERRED", source_text=primary_quote, priority=PRIORITY_INFERRED,
    )
    kept, issues = check_candidates([aggregate, primary], doc)
    metric_rows = [item for item in kept if item.path == "research.evaluation.metrics"]
    assert len(metric_rows) == 1
    assert metric_rows[0].review_required is False
    assert not [item for item in issues if item.get("dropped")]
    merged = merge_candidates(kept, "algorithm_optimization")
    metrics = merged["protocol"]["research"]["evaluation"]["metrics"]
    assert [metric["range"] for metric in metrics] == [[0, 100], [0, 100], [0, 100]]


def test_agent_first_requires_external_transfer_authorization():
    client, headers = _client_and_csrf()
    pid = _draft(client, headers, "Agent First Auth Test")
    r = client.post(
        f"/api/builder/{pid}/spec-import?sync=true",
        json={
            "files": [{"filename": "program.md", "content": "# T\n\n## Research Question\nA question long enough?\n"}],
            "mode": "agent_first",
            "allow_external_transfer": False,
        },
        headers=headers,
    )
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "allow_external_transfer" in (detail if isinstance(detail, str) else detail.get("message", ""))


def test_agent_first_import_with_original_program_md():
    if not ORIGINAL.exists():
        pytest.skip("original program.md is not present on this machine")
    _ensure_provider()
    client, headers = _client_and_csrf()
    pid = _draft(client, headers, "Agent First Video Acceptance")
    text = ORIGINAL.read_text(encoding="utf-8")
    spec = _agent_spec(text)

    r = client.post(
        f"/api/builder/{pid}/spec-import?sync=true",
        json={
            "files": [{"filename": "program.md", "content": text}],
            "allow_external_transfer": True,
            "provider": "qwen_work",
            "mode": "agent_first",
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    job = r.json()["job"]
    assert job["source"]["mode"] == "agent_first"
    assert job["semantic"]["status"] == "queued"
    task_id = job["semantic"]["task_id"]
    assert task_id

    claimed = bridge.claim_task("qwen_work", "test-worker", task_id)
    assert claimed["task"] and claimed["task"]["task_id"] == task_id
    lease_id = claimed["task"]["lease"]["lease_id"]
    bridge.submit_result(task_id, lease_id, {
        "task_id": task_id,
        "status": "completed",
        "summary": "agent-first acceptance fixture with verbatim quotes",
        "structured_result": {"spec": spec},
        "usage": {"estimated": True, "source": "test_fixture"},
    })

    r = client.get(f"/api/builder/{pid}/spec-import/{job['id']}", headers=headers)
    assert r.status_code == 200, r.text
    job = r.json()["job"]
    assert job["semantic"]["status"] == "completed"
    assert job["state"] in {"REVIEW_REQUIRED", "PARTIAL_SUCCESS"}

    protocol = job["parsed"]["protocol"]
    optimization = protocol["research"]["optimization"]
    evaluation = protocol["research"]["evaluation"]
    dataset = protocol["research"]["dataset"]
    baseline = protocol["research"]["baseline"]
    resources = job["parsed"]["resources"]

    assert optimization["primary_metric"] == "quality_score"
    assert optimization["direction"] == "maximize"
    assert optimization["minimum_improvement"] == 0.5
    assert all(metric["range"] == [0, 100] for metric in evaluation["metrics"])
    assert dataset["name"] and dataset["size"] == 120
    assert dataset["split"] == {"dev": 72, "validation": 24, "holdout": 24}
    assert baseline["name"] == "Greedy Baseline"
    assert baseline["kind"] == "script"
    assert evaluation["evaluator"]["kind"] == "command.custom"
    assert resources["experiment_budget"] == 12
    assert resources["wall_time_hours"] == 1
    assert resources["per_experiment_timeout_s"] == 180
    assert resources["max_research_branches"] == 2
    assert len([h for h in resources["harnesses"] if h["enabled"]]) == 3
    assert job["validation"]["summary"]["errors"] == 0
    assert job["validation"]["valid"] is True
    assert job["conflicts"] == []
    # Both sources now agree on the primary metric: the deterministic extractor
    # reads `主指标 quality_score` instead of misreading the description, so no
    # scientific scalar has to be discarded.  (The fragmented explicit metric
    # table may still be superseded by the coherent Agent table.)
    assert not [
        item for item in job["parsed"]["consistency"]
        if item.get("dropped")
        and item.get("path") in {
            "research.evaluation.primary_metric",
            "research.evaluation.optimization_direction",
            "research.evaluation.minimum_improvement",
        }
    ]

    r = client.post(f"/api/builder/{pid}/spec-import/{job['id']}/confirm", headers=headers)
    assert r.status_code == 200, r.text
    builder = r.json()["builder"]
    assert builder["project"]["state"] == "DESIGNING"
    assert builder["protocol"]["research"]["optimization"]["primary_metric"] == "quality_score"


def test_deterministic_original_program_extracts_grounded_scientific_fields():
    """Deterministic import of the acceptance program must not fail the gate.

    Regression: `主指标 quality_score：...` was read as the description
    (`m_0`), `优化方向：maximize；最小改进阈值为 0.5 分` was flipped to
    `minimize`, and dataset/baseline/objectives stayed at template defaults
    because the document has no dedicated sections.  The result was a red
    "科学字段门禁未通过" error on the one-click research page.
    """
    if not ORIGINAL.exists():
        pytest.skip("original program.md is not present on this machine")
    client, headers = _client_and_csrf()
    pid = _draft(client, headers, "Deterministic Video Gate")
    text = ORIGINAL.read_text(encoding="utf-8")
    r = client.post(
        f"/api/builder/{pid}/spec-import?sync=true",
        json={"files": [{"filename": "program.md", "content": text}]},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    job = r.json()["job"]
    assert job["semantic"]["status"] == "skipped"
    codes = {(issue["path"], issue["code"]) for issue in job["validation"]["errors"]}
    assert not codes, codes

    optimization = job["parsed"]["protocol"]["research"]["optimization"]
    assert optimization["primary_metric"] == "quality_score"
    assert optimization["direction"] == "maximize"
    assert optimization["minimum_improvement"] == 0.5
    assert job["parsed"]["protocol"]["research_type"] == "algorithm_optimization"

    r = client.post(f"/api/builder/{pid}/spec-import/{job['id']}/confirm", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["builder"]["project"]["state"] == "DESIGNING"


def test_ungrounded_scientific_fields_still_block_confirmation():
    """A draft whose scientific fields are only template defaults must stay blocked."""
    client, headers = _client_and_csrf()
    pid = _draft(client, headers, "Gate Still Blocks")
    r = client.post(
        f"/api/builder/{pid}/spec-import?sync=true",
        json={"files": [{"filename": "program.md", "content": "# 只有标题\\n\\n## 研究问题\\n这是一个足够长但缺少其余字段的研究问题吗？\\n"}]},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    job = r.json()["job"]
    codes = {(issue["path"], issue["code"]) for issue in job["validation"]["errors"]}
    assert ("research.evaluation.primary_metric", "scientific_default") in codes
    r = client.post(f"/api/builder/{pid}/spec-import/{job['id']}/confirm", headers=headers)
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert "科学字段门禁" in (detail if isinstance(detail, str) else detail.get("message", ""))