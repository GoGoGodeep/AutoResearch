from __future__ import annotations

import copy
import json

import pytest

from auto_research.research import importer, planner
from auto_research.research.evaluators import (
    classification_metrics,
    evidence_metrics,
    pareto_front,
    weighted_score,
)
from auto_research.research.lifecycle import lifecycle_view
from auto_research.research.schema import (
    default_protocol,
    default_resources,
    protocol_hash,
    validate_protocol,
)
from auto_research.research.types import TYPE_ORDER, form_schema, templates


def valid_algorithm_protocol() -> tuple[dict, dict]:
    protocol = default_protocol("algorithm_optimization")
    protocol["definition"].update({
        "question": "Can rule mutations improve macro-F1 on the fixed split?",
        "objectives": ["Improve macro-F1 by at least 0.01", "Keep latency below 5 ms"],
        "background": "Support tickets are routed by deterministic keyword rules.",
    })
    protocol["research"]["hypotheses"] = [{
        "statement": "Adding class-specific keyword weights increases macro-F1.",
        "rationale": "The baseline is weak on at least one class.",
        "falsification": "Improvement is below 0.01 or not statistically supported.",
    }]
    protocol["research"]["routes"] = [{
        "name": "Controlled single-variable mutation",
        "description": "Change one rule weight at a time.",
        "risk": "Dev overfitting",
    }]
    protocol["research"]["dataset"].update({"name": "synthetic_support_router_v1", "kind": "builtin"})
    protocol["research"]["baseline"].update({"name": "baseline_weighted_rules_v0", "kind": "builtin", "ref": "rule_router_v0"})
    resources = default_resources("algorithm_optimization")
    return protocol, resources


def test_templates_and_dynamic_schema_are_distinct():
    assert set(TYPE_ORDER) == {
        "algorithm_optimization", "prompt_agent_optimization", "exploratory_research",
        "paper_reproduction", "model_optimization", "custom",
    }
    assert len(templates()) == 6
    alg = form_schema("algorithm_optimization")
    prompt = form_schema("prompt_agent_optimization")
    assert alg["default_evaluator"] == "builtin.rule_router"
    assert prompt["default_evaluator"] == "hybrid"
    assert prompt["execution_profile"] == "harness_intensive"
    assert alg["metric_presets"][0]["name"] == "macro_f1"


def test_valid_protocol_passes_and_hash_is_stable():
    protocol, resources = valid_algorithm_protocol()
    result = validate_protocol(protocol, resources, "algorithm_optimization")
    assert result["valid"], result["errors"]
    h1 = protocol_hash(result["protocol"], result["resources"])
    h2 = protocol_hash(copy.deepcopy(result["protocol"]), copy.deepcopy(result["resources"]))
    assert h1 == h2
    # provenance timestamps are excluded from the hash
    changed = copy.deepcopy(result["protocol"])
    changed["provenance"]["generated_at"] = "2030-01-01T00:00:00Z"
    assert protocol_hash(changed, result["resources"]) == h1


def test_hard_constraint_requires_threshold():
    protocol, resources = valid_algorithm_protocol()
    protocol["research"]["evaluation"]["metrics"][2]["constraint"] = None
    result = validate_protocol(protocol, resources, "algorithm_optimization")
    assert not result["valid"]
    assert any(x["path"].endswith("constraint") for x in result["errors"])


def test_weighted_and_pareto_validation():
    protocol, resources = valid_algorithm_protocol()
    protocol["research"]["evaluation"]["mode"] = "weighted"
    result = validate_protocol(protocol, resources, "algorithm_optimization")
    assert any(x["code"] == "weight_sum" for x in result["warnings"])
    protocol["research"]["evaluation"]["mode"] = "pareto"
    protocol["research"]["evaluation"]["metrics"] = protocol["research"]["evaluation"]["metrics"][:1]
    result = validate_protocol(protocol, resources, "algorithm_optimization")
    assert any(x["code"] == "pareto" for x in result["errors"])


def test_external_evaluator_is_warning_at_design_time():
    protocol, resources = valid_algorithm_protocol()
    protocol["research"]["evaluation"]["evaluator"]["kind"] = "llm_judge"
    result = validate_protocol(protocol, resources, "algorithm_optimization")
    assert result["valid"]
    assert any(x["code"] == "external_channel" for x in result["warnings"])


def test_classification_metrics_and_weighted_score():
    metrics = classification_metrics(["A", "A", "B", "B"], ["A", "B", "B", "B"])
    assert metrics["accuracy"] == 0.75
    assert metrics["macro_f1"] > 0
    specs = [
        {"name": "accuracy", "range": [0, 1], "direction": "maximize", "weight": 0.5},
        {"name": "macro_f1", "range": [0, 1], "direction": "maximize", "weight": 0.5},
    ]
    score = weighted_score(metrics, specs)
    assert 0 <= score["score"] <= 1
    assert len(score["contributions"]) == 2


def test_pareto_front_keeps_non_dominated():
    records = [
        {"score": 0.8, "latency": 5.0},
        {"score": 0.7, "latency": 4.0},
        {"score": 0.6, "latency": 6.0},
    ]
    front = pareto_front(records, [
        {"metric": "score", "direction": "maximize"},
        {"metric": "latency", "direction": "minimize"},
    ])
    assert front == [0, 1]


def test_evidence_metrics_only_measures_traceability():
    result = evidence_metrics([
        {"claim": "a", "evidence": [{"artifact_id": "art_1"}]},
        {"claim": "b", "evidence": []},
    ])
    assert result["evidence_strength"] == 0.5
    assert result["verified_claims"] == 1


def test_program_md_import_builds_real_protocol():
    program = """---
name: Imported Router Study
research_type: algorithm_optimization
---
# Imported Router Study

## Objective
- Improve macro-F1 by 0.01.
- Keep latency under 5 ms.

## Research Question
Can keyword rules improve routing?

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
- Controlled mutations.
"""
    parsed = importer.analyze_import([{"filename": "program.md", "content": program}])
    assert parsed["research_type"] == "algorithm_optimization"
    assert parsed["definition"]["name"] == "Imported Router Study"
    assert parsed["definition"]["question"] == "Can keyword rules improve routing?"
    assert parsed["protocol"]["research"]["dataset"]["name"] == "synthetic_support_router_v1"
    assert parsed["summary"]["metrics"] == 1
    assert parsed["documents"]["source/program.md"]["content"] == program
    result = validate_protocol(parsed["protocol"], parsed["resources"], parsed["research_type"])
    assert result["valid"], result["errors"]


def test_import_conflicts_are_reported():
    program = "# P\n\n## Objective\n- Improve accuracy.\n\n## Research Question\nCan it work?\n"
    research = """research_type: algorithm_optimization
definition:
  question: A different question?
  objectives: [Improve F1]
research:
  dataset: {name: ds, kind: builtin}
  baseline: {name: baseline, kind: builtin, ref: rule_router_v0}
  evaluation:
    metrics:
      - {name: macro_f1, description: f1, unit: ratio, range: [0,1], direction: maximize, role: primary, weight: 1, minimum_improvement: 0.01, improvement_type: absolute, hard_constraint: false, statistical_method: paired_bootstrap}
"""
    parsed = importer.analyze_import([
        {"filename": "program.md", "content": program},
        {"filename": "research.yaml", "content": research},
    ])
    assert any(c["path"] == "definition.question" for c in parsed["conflicts"])
    assert parsed["definition"]["question"] == "A different question?"


def test_deterministic_planner_is_labelled_and_has_no_fake_literature():
    protocol, resources = valid_algorithm_protocol()
    project = {
        "id": "prj_test_planner", "name": "Planner test", "research_type": "algorithm_optimization",
        "protocol_json": json.dumps(protocol), "resources_json": json.dumps(resources),
    }
    plan = planner._deterministic_plan(project)
    validated, issues = planner.validate_plan(plan)
    assert validated, issues
    assert validated["literature"] == []
    assert validated["feasibility"]["status"] in {"feasible", "feasible_with_risks", "not_feasible", "unknown"}
    assert validated["hypotheses"] and all(h["falsification"] for h in validated["hypotheses"])
    assert plan["understanding"]


def test_lifecycle_specs_cover_new_states():
    for state in ("SCOPING", "DESIGNING", "REVIEW_REQUIRED", "PREPARING", "VALIDATING", "READY"):
        view = lifecycle_view(state)
        assert view["current"]["state"] == state
        assert view["current"]["description"]
    assert len(lifecycle_view("DRAFT")["stages"]) >= 9