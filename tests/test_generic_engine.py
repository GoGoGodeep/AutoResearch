from __future__ import annotations

import shutil
from pathlib import Path

import yaml

from auto_research import db
from auto_research.config import get_settings, now_iso
from auto_research.research import preparation
from auto_research.research.engine import Engine
from auto_research.research.execution import CandidateSource, EvaluatorAdapter, HoldoutFinalizer
from auto_research.research.execution.command import CommandEvaluator, CommandHoldoutFinalizer, ConfigGridSource
from auto_research.research.quickstart import _start_project, create_import_project
from auto_research.research.schema import normalize_protocol, normalize_resources

FIXTURE = Path(__file__).resolve().parents[1] / "projects" / "generic_demo"
FILES = ["generate.py", "baseline.py", "candidate.py", "evaluator.py", "program.md", "research.yaml"]


def _setup_project() -> str:
    data = yaml.safe_load((FIXTURE / "research.yaml").read_text(encoding="utf-8"))
    protocol = normalize_protocol(data, "algorithm_optimization")
    resources = normalize_resources(data.get("resources") or {}, "algorithm_optimization")
    project = create_import_project(name="Generic Command Engine Test", actor=None)
    pid = project["id"]
    repo = get_settings().workspaces_dir / pid / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copy2(FIXTURE / name, repo / name)
    with db.tx() as conn:
        conn.execute(
            "UPDATE projects SET protocol_json=?, resources_json=?, updated_at=? WHERE id=?",
            (db.json_dump(protocol), db.json_dump(resources), now_iso(), pid),
        )
    return pid


def test_execution_contracts_are_implemented():
    data = yaml.safe_load((FIXTURE / "research.yaml").read_text(encoding="utf-8"))
    protocol = normalize_protocol(data, "algorithm_optimization")
    resources = normalize_resources(data.get("resources") or {}, "algorithm_optimization")
    evaluator = CommandEvaluator("prj_contract_test", protocol, resources)
    assert isinstance(ConfigGridSource(protocol), CandidateSource)
    assert isinstance(evaluator, EvaluatorAdapter)
    assert isinstance(CommandHoldoutFinalizer(evaluator), HoldoutFinalizer)


def test_generic_project_end_to_end_with_own_generator_baseline_evaluator():
    pid = _setup_project()
    project = dict(db.query_one("SELECT * FROM projects WHERE id=?", (pid,)))
    preparation.freeze_protocol(project)
    project = dict(db.query_one("SELECT * FROM projects WHERE id=?", (pid,)))
    prepared = preparation.prepare_project(project)
    assert prepared["state"] == "READY", prepared["preflight"]["blocking"]
    # Generic projects must not be seeded with the rule-router demo files.
    repo = get_settings().workspaces_dir / pid / "repo"
    assert (repo / "generate.py").exists()
    assert not (repo / "configs" / "baseline.json").exists()

    project = dict(db.query_one("SELECT * FROM projects WHERE id=?", (pid,)))
    _start_project(project)
    engine = Engine(once=True)
    for _ in range(20):
        current = dict(db.query_one("SELECT * FROM projects WHERE id=?", (pid,)))
        if current["state"] in {"COMPLETED", "BLOCKED", "FAILED", "STOPPED"}:
            break
        engine.step_project(pid)
    final = dict(db.query_one("SELECT * FROM projects WHERE id=?", (pid,)))
    assert final["state"] == "COMPLETED", final
    baseline = db.json_load(final["baseline_json"], {})
    final_json = db.json_load(final["final_json"], {})
    assert baseline["score"] > 0
    assert final_json["holdout"]["valid"] is True
    assert final_json["holdout"]["verified"] is True
    assert final_json["holdout"]["candidate_score"] > final_json["holdout"]["baseline_score"]
    assert final["best_experiment_id"]
    assert float(final["best_score"]) > float(baseline["score"])
    plans = db.query_one("SELECT COUNT(*) AS n FROM experiment_plans WHERE project_id=?", (pid,))["n"]
    results = db.query_one("SELECT COUNT(*) AS n FROM experiment_results WHERE project_id=?", (pid,))["n"]
    assert plans >= 2
    assert results >= 1
    report = final_json.get("report", {}).get("markdown", "")
    assert "执行适配器：`command`" in report
    assert "Holdout" in report
    assert "quality_score" in report