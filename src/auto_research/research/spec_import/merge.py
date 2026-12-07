"""Configuration merge, conflict detection and protocol normalization.

Priority (highest first):
1. explicit user edit / confirmed value
2. structured domain file (research.yaml, evaluation_spec.yaml, ...)
3. explicit Markdown definition
4. deterministic derivation from Markdown
5. Agent inference
6. system default

Protected fields are never overwritten silently: any disagreement is recorded as
a conflict for review.  Confirmed fields from an earlier import stay locked
until the user explicitly edits them.
"""
from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from ..schema import default_protocol, default_resources, normalize_protocol, normalize_resources
from ..types import type_profile
from .provenance import (
    Candidate,
    FIELD_REGISTRY,
    PRIORITY_CONFIRMED,
    PRIORITY_DEFAULT,
    PRIORITY_DERIVED,
    PRIORITY_EXPLICIT,
    PRIORITY_INFERRED,
    PRIORITY_STRUCTURED,
    PRIORITY_USER,
    PROTECTED_FIELDS,
    get_path,
    is_scientific_field,
    set_path,
)

_PATH_ALIASES = {
    "research.evaluation.primary_metric": "research.optimization.primary_metric",
    "research.evaluation.optimization_direction": "research.optimization.direction",
    "research.evaluation.minimum_improvement": "research.optimization.minimum_improvement",
    "research.evaluation.improvement_type": "research.optimization.improvement_type",
}

_SPECIALIST_PATHS = {
    "research.evaluation.metric_range",
    "research.evaluation.metric_unit",
    "research.evaluation.metric_description",
    "research.evaluation.metric_weights",
    "research.evaluation.secondary_metrics",
    "research.evaluation.hard_constraints",
    "research.evaluation.evaluation_protection",
    "research.evaluation.holdout_protection",
    "research.evaluation.statistical_validation",
    "research.dataset.development_set_size",
    "research.dataset.validation_set_size",
    "research.dataset.holdout_set_size",
    "definition.artifacts",
    "definition.acceptance_criteria",
    "resources.total_time_budget",
    "resources.agent_task_timeout",
}

_HARNESS_ORDER = ["workbuddy", "qwen_work", "doubao_work"]


def _normalize_numbers(value: Any) -> Any:
    """Make 1 and 1.0 comparable so an int/float difference is not a conflict."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return round(float(value), 9)
    if isinstance(value, dict):
        return {key: _normalize_numbers(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize_numbers(item) for item in value]
    return value


def _canonical(value: Any) -> str:
    try:
        return json.dumps(_normalize_numbers(value), sort_keys=True, ensure_ascii=False, default=str)
    except TypeError:
        return repr(value)


def _value_missing(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _map_path(path: str) -> str:
    return _PATH_ALIASES.get(path, path)


def _is_protocol_path(path: str) -> bool:
    return path.startswith("definition.") or path.startswith("research.")


def group_candidates(candidates: list[Candidate]) -> dict[str, list[Candidate]]:
    grouped: dict[str, list[Candidate]] = {}
    for candidate in candidates:
        path = _map_path(candidate.path)
        if path in _SPECIALIST_PATHS:
            continue
        grouped.setdefault(path, []).append(candidate)
    return grouped


def detect_conflicts(grouped: dict[str, list[Candidate]]) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    for path, group in grouped.items():
        distinct = {_canonical(c.value) for c in group if not _value_missing(c.value)}
        if len(distinct) < 2:
            continue
        ranked = sorted(group, key=lambda c: (c.priority, 0 if c.source_type == "EXPLICIT" else 1))
        winner = ranked[0]
        values = [
            {
                "value": c.value,
                "source_type": c.source_type,
                "source_file": c.source_file,
                "source_section": c.source_section,
                "source_line_range": list(c.source_line_range) if c.source_line_range else None,
                "priority": c.priority,
            }
            for c in ranked
        ]
        conflicts.append({
            "path": path,
            "label": next((f.label for f in FIELD_REGISTRY if f.path == path), path.split(".")[-1]),
            "values": values,
            "winner": winner.value,
            "winner_source": winner.source_type,
            "protected": path in PROTECTED_FIELDS,
            "scientific": is_scientific_field(path),
            "requires_review": True,
            "resolution": "按来源优先级选择最高优先级值；受保护字段需用户确认",
        })
    return conflicts


def _add_current_values(
    candidates: list[Candidate],
    current_protocol: dict[str, Any] | None,
    current_resources: dict[str, Any] | None,
    confirmed_fields: set[str],
    decisions: dict[str, dict[str, Any]],
) -> list[Candidate]:
    out = list(candidates)
    source: dict[str, Any] = {}
    if current_protocol:
        source.update(current_protocol)
    if current_resources:
        source["resources"] = current_resources
    for path in confirmed_fields:
        value = get_path(source, path)
        if _value_missing(value):
            continue
        out.append(Candidate(
            path=path, value=value, source_type="USER_CONFIRMED", method="confirmed.previous_import",
            confidence="high", review_required=False, notes="上一轮导入中由用户确认，保持锁定",
            priority=PRIORITY_CONFIRMED,
        ))
    for path, decision in decisions.items():
        action = str(decision.get("action") or "")
        if action in {"edit", "accept"} and "value" in decision:
            out.append(Candidate(
                path=path, value=decision["value"], source_type="USER_EDIT", method="review.decision",
                confidence="high", review_required=False,
                notes="用户在审核页面接受/修改", priority=PRIORITY_USER,
            ))
    return out


def merge_candidates(
    candidates: list[Candidate],
    research_type: str,
    *,
    current_protocol: dict[str, Any] | None = None,
    current_resources: dict[str, Any] | None = None,
    confirmed_fields: set[str] | None = None,
    decisions: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    confirmed_fields = confirmed_fields or set()
    decisions = decisions or {}
    rejected = {p for p, d in decisions.items() if str(d.get("action")) == "reject"}
    decided = {
        _map_path(p) for p, d in decisions.items()
        if str(d.get("action")) in {"accept", "edit"} and "value" in d
    }
    all_candidates = _add_current_values(candidates, current_protocol, current_resources, confirmed_fields, decisions)
    filtered = [c for c in all_candidates if _map_path(c.path) not in rejected]
    # An explicit user decision is authoritative: lower-priority candidates for
    # the same field must not keep the field in a permanent CONFLICT state.
    filtered = [
        c for c in filtered
        if _map_path(c.path) not in decided or c.source_type in {"USER_EDIT", "USER_CONFIRMED"}
    ]
    grouped = group_candidates(filtered)
    conflicts = detect_conflicts(grouped)
    protocol = default_protocol(research_type)
    resources = default_resources(research_type)
    applied: list[Candidate] = []
    for path, group in sorted(grouped.items(), key=lambda item: (item[0].count("."), item[0])):
        winner = sorted(group, key=lambda c: (c.priority, 0 if c.source_type == "EXPLICIT" else 1))[0]
        target = protocol if _is_protocol_path(path) else resources
        if not _is_protocol_path(path) and not path.startswith("resources."):
            continue
        set_path(target, path.replace("resources.", "", 1) if path.startswith("resources.") else path, deepcopy(winner.value))
        applied.append(winner)

    # Specialist values that describe the primary metric rather than a standalone field.
    specialist = {c.path: c for c in filtered if c.path in _SPECIALIST_PATHS}
    metrics = protocol["research"]["evaluation"].get("metrics") or []
    _ensure_primary_metric(protocol, specialist)
    _merge_metric_specials(protocol, metrics, specialist)
    _merge_dataset_split(protocol, specialist)
    _merge_evaluator_specials(protocol, specialist)
    _align_evaluator_defaults(protocol, research_type)
    _normalize_harnesses(resources)
    _derive_stop_conditions(protocol, resources)
    _normalize_gpu(protocol, resources, research_type)

    protocol = normalize_protocol(protocol, research_type)
    resources = normalize_resources(resources, research_type)
    _normalize_metrics_after_schema(protocol)
    _ensure_primary_metric(protocol, specialist)
    _finalize_metric_roles(protocol)
    return {
        "protocol": protocol,
        "resources": resources,
        "conflicts": conflicts,
        "applied": applied,
        "specialist": specialist,
    }


def _merge_metric_specials(
    protocol: dict[str, Any], metrics: list[dict[str, Any]], specialist: dict[str, Candidate],
) -> None:
    if not metrics:
        return
    primary_name = str(protocol["research"].get("optimization", {}).get("primary_metric") or "")
    primary = next((m for m in metrics if m.get("name") == primary_name), None)
    rng = specialist.get("research.evaluation.metric_range")
    unit = specialist.get("research.evaluation.metric_unit")
    desc = specialist.get("research.evaluation.metric_description")
    if primary:
        if rng and isinstance(rng.value, list) and len(rng.value) == 2:
            primary["range"] = [float(rng.value[0]), float(rng.value[1])]
        if unit and unit.value:
            primary["unit"] = str(unit.value)
        if desc and desc.value:
            primary["description"] = str(desc.value)[:500]
    weights = specialist.get("research.evaluation.metric_weights")
    if weights and isinstance(weights.value, dict):
        for m in metrics:
            if m.get("name") in weights.value:
                try:
                    m["weight"] = float(weights.value[m["name"]])
                except (TypeError, ValueError):
                    pass
    if rng and isinstance(rng.value, list) and len(rng.value) == 2:
        # Component metrics share the composite score's dimension unless explicitly ranged.
        for m in metrics:
            if not m.get("range") or m.get("range") == [0, 1]:
                if primary and m is not primary:
                    m["range"] = [float(rng.value[0]), float(rng.value[1])]


def _ensure_primary_metric(protocol: dict[str, Any], specialist: dict[str, Candidate]) -> None:
    evaluation = protocol["research"]["evaluation"]
    metrics = evaluation.setdefault("metrics", [])
    optimization = protocol["research"].setdefault("optimization", {})
    primary_name = str(optimization.get("primary_metric") or "").strip()
    if not primary_name:
        if metrics:
            primary_name = str(metrics[0].get("name") or "")
            optimization["primary_metric"] = primary_name
        else:
            return
    existing = next((m for m in metrics if m.get("name") == primary_name), None)
    rng = specialist.get("research.evaluation.metric_range")
    unit = specialist.get("research.evaluation.metric_unit")
    if existing is None:
        existing = {
            "name": primary_name,
            "description": f"{primary_name}（从导入文档提取的复合主指标）",
            "unit": str(unit.value) if unit and unit.value else "score",
            "range": [float(rng.value[0]), float(rng.value[1])] if rng and isinstance(rng.value, list) and len(rng.value) == 2 else [0, 1],
            "direction": str(optimization.get("direction") or "maximize"),
            "role": "primary",
            "weight": 1.0,
            "minimum_improvement": float(optimization.get("minimum_improvement") or 0.0),
            "improvement_type": str(optimization.get("improvement_type") or "absolute"),
            "hard_constraint": False,
            "statistical_method": "paired_bootstrap",
        }
        metrics.insert(0, existing)
    else:
        existing["role"] = "primary"
        if not existing.get("range") or existing.get("range") == [0, 1]:
            if rng and isinstance(rng.value, list) and len(rng.value) == 2:
                existing["range"] = [float(rng.value[0]), float(rng.value[1])]
        if not existing.get("description"):
            existing["description"] = f"主指标 {primary_name}"
        existing["minimum_improvement"] = float(optimization.get("minimum_improvement") or 0.0)
        existing["improvement_type"] = str(optimization.get("improvement_type") or "absolute")
    optimization["direction"] = str(existing.get("direction") or optimization.get("direction") or "maximize")


def _normalize_metrics_after_schema(protocol: dict[str, Any]) -> None:
    metrics = protocol["research"]["evaluation"].get("metrics") or []
    cleaned: list[dict[str, Any]] = []
    for m in metrics:
        if not isinstance(m, dict):
            continue
        item = {k: v for k, v in m.items() if k not in {"display_name", "source_line_range"}}
        item["name"] = str(item.get("name") or "metric")
        item["description"] = str(item.get("description") or item["name"])[:500]
        item["unit"] = str(item.get("unit") or "ratio")
        rng = item.get("range")
        if not isinstance(rng, list) or len(rng) != 2:
            item["range"] = [0, 1]
        weight = item.get("weight")
        try:
            item["weight"] = float(weight) if weight is not None else 0.0
        except (TypeError, ValueError):
            item["weight"] = 0.0
        cleaned.append(item)
    # Weights may be given as 25 rather than 25%.  Do not let the composite
    # primary metric's 1.0 weight trigger a false percent conversion.
    component_total = sum(
        float(m.get("weight") or 0) for m in cleaned if str(m.get("role")) != "primary"
    )
    if 1.5 < component_total <= 100.5:
        for m in cleaned:
            if str(m.get("role")) != "primary":
                m["weight"] = float(m.get("weight") or 0) / 100.0
    protocol["research"]["evaluation"]["metrics"] = cleaned


def _finalize_metric_roles(protocol: dict[str, Any]) -> None:
    metrics = protocol["research"]["evaluation"].get("metrics") or []
    primary_name = str(protocol["research"]["optimization"].get("primary_metric") or "")
    primary = next((m for m in metrics if m.get("name") == primary_name), None)
    for m in metrics:
        m["role"] = "primary" if primary is not None and m is primary else "secondary"
    if primary is not None and str(protocol["research"]["evaluation"].get("mode")) != "weighted":
        primary["weight"] = 1.0


def _merge_dataset_split(protocol: dict[str, Any], specialist: dict[str, Candidate]) -> None:
    dataset = protocol["research"].setdefault("dataset", {})
    split = dataset.get("split") if isinstance(dataset.get("split"), dict) else {}
    for key, path in (("dev", "research.dataset.development_set_size"),
                      ("validation", "research.dataset.validation_set_size"),
                      ("holdout", "research.dataset.holdout_set_size")):
        cand = specialist.get(path)
        if cand and isinstance(cand.value, (int, float)):
            split[key] = int(cand.value)
    if split:
        dataset["split"] = split


def _merge_evaluator_specials(protocol: dict[str, Any], specialist: dict[str, Candidate]) -> None:
    evaluator = protocol["research"]["evaluation"].setdefault("evaluator", {})
    path = specialist.get("research.evaluation.evaluator.path")
    if path and path.value:
        evaluator["path"] = str(path.value)
    protection = specialist.get("research.evaluation.evaluation_protection")
    if protection and protection.value is not None:
        evaluator["protected"] = bool(protection.value)
    stats = specialist.get("research.evaluation.statistical_validation")
    if stats and isinstance(stats.value, str) and stats.value.strip():
        validation = protocol["research"]["evaluation"].setdefault("validation", {})
        validation["notes"] = stats.value[:1000]


def _align_evaluator_defaults(protocol: dict[str, Any], research_type: str) -> None:
    """Keep evaluator profile/notes consistent with an overridden kind.

    The protocol template describes the research type's default evaluator.
    When an import selects ``command.custom``, the template's rule-router
    profile and note must not survive, otherwise preflight and reports describe
    the wrong evaluator.  Profile/notes explicitly supplied by the document
    differ from the template and are preserved.
    """
    evaluator = protocol["research"]["evaluation"].setdefault("evaluator", {})
    if str(evaluator.get("kind") or "") != "command.custom":
        return
    default_notes = str(type_profile(research_type).get("evaluator_notes") or "")
    if str(evaluator.get("profile") or "") in {"", "fixed_rule_router_evaluator_v1"}:
        evaluator["profile"] = "research_evaluator_v1"
    if str(evaluator.get("notes") or "") in {"", default_notes}:
        evaluator["notes"] = (
            "自定义评估器需要提供独立命令（evaluate.py）；"
            "预检将验证命令可用性、输出格式与结果保护边界。"
        )


def _normalize_harnesses(resources: dict[str, Any]) -> None:
    existing = {h.get("provider"): h for h in resources.get("harnesses") or [] if isinstance(h, dict)}
    out = []
    for provider in _HARNESS_ORDER:
        row = existing.get(provider) or {"provider": provider, "enabled": False, "max_concurrency": 1}
        row["max_concurrency"] = int(row.get("max_concurrency") or 1)
        out.append(row)
    resources["harnesses"] = out


def _derive_stop_conditions(protocol: dict[str, Any], resources: dict[str, Any]) -> None:
    stop = protocol["research"].setdefault("stop_conditions", {})
    optimization = protocol["research"].setdefault("optimization", {})
    stop.setdefault("target_metric", optimization.get("primary_metric"))
    if optimization.get("minimum_improvement") is not None:
        stop.setdefault("minimum_improvement", optimization.get("minimum_improvement"))
        stop.setdefault("minimum_improvement_type", optimization.get("improvement_type"))
    if resources.get("experiment_budget") is not None:
        stop.setdefault("maximum_iterations", resources.get("experiment_budget"))
    if resources.get("max_research_branches") is not None:
        stop.setdefault("maximum_research_branches", resources.get("max_research_branches"))
    conditions = list(resources.get("stop_conditions") or [])
    derived = []
    if stop.get("target_metric") and stop.get("target_improvement") is not None:
        derived.append(f"target_metric_reached:{stop['target_metric']}>={stop['target_improvement']}")
    if stop.get("maximum_iterations") is not None:
        derived.append(f"max_iterations:{stop['maximum_iterations']}")
    if resources.get("wall_time_hours") is not None:
        derived.append(f"max_runtime_hours:{resources['wall_time_hours']}")
    if resources.get("no_progress_threshold") is not None:
        derived.append(f"no_improvement_window:{resources['no_progress_threshold']}")
    for item in derived:
        if item not in conditions:
            conditions.append(item)
    if "user_stop" not in conditions:
        conditions.append("user_stop")
    resources["stop_conditions"] = conditions[:40]


def _normalize_gpu(protocol: dict[str, Any], resources: dict[str, Any], research_type: str) -> None:
    gpu = int(resources.get("gpu_budget_mib") or 0)
    concurrency = resources.get("gpu_concurrency")
    if gpu == 0:
        resources["execution_profile"] = "cpu_only"
        resources["gpu_concurrency"] = 0
        resources["max_concurrency"] = 1
    else:
        resources["gpu_concurrency"] = 1 if concurrency in (None, 0) else int(concurrency)
        resources["max_concurrency"] = 1
    if research_type == "model_optimization" and gpu == 0:
        # Keep the explicit document value; semantic validation will report the conflict.
        resources["gpu_concurrency"] = 0


def diff_protocol(
    current: dict[str, Any],
    proposed: dict[str, Any],
    *,
    current_resources: dict[str, Any] | None = None,
    proposed_resources: dict[str, Any] | None = None,
    confirmed_fields: set[str] | None = None,
) -> dict[str, Any]:
    confirmed_fields = confirmed_fields or set()

    def walk(a: Any, b: Any, prefix: str = "") -> list[dict[str, Any]]:
        changes: list[dict[str, Any]] = []
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(set(a) | set(b)):
                changes.extend(walk(a.get(key), b.get(key), f"{prefix}.{key}" if prefix else key))
            return changes
        if _canonical(a) != _canonical(b):
            changes.append({
                "path": prefix,
                "label": next((f.label for f in FIELD_REGISTRY if f.path == prefix), prefix.split(".")[-1]),
                "old": a,
                "new": b,
                "kind": "added" if _value_missing(a) and not _value_missing(b)
                else "removed" if not _value_missing(a) and _value_missing(b) else "changed",
                "locked": prefix in confirmed_fields,
            })
        return changes

    changes = walk(current, proposed)
    changes.extend([
        {**c, "path": f"resources.{c['path']}", "locked": f"resources.{c['path']}" in confirmed_fields}
        for c in walk(current_resources or {}, proposed_resources or {})
    ])
    return {
        "changes": changes,
        "added": [c for c in changes if c["kind"] == "added"],
        "removed": [c for c in changes if c["kind"] == "removed"],
        "modified": [c for c in changes if c["kind"] == "changed"],
        "locked": [c for c in changes if c.get("locked")],
        "counts": {
            "added": sum(1 for c in changes if c["kind"] == "added"),
            "removed": sum(1 for c in changes if c["kind"] == "removed"),
            "modified": sum(1 for c in changes if c["kind"] == "changed"),
        },
    }