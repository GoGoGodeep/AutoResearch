"""Structured configuration file parsing (research.yaml, evaluation_spec.yaml, ...).

These files are treated as *data*.  YAML is loaded with ``safe_load`` (no custom
tags), JSON is bounded in size/depth, and every leaf value becomes a candidate
with a higher priority than Markdown inferences but lower than an explicit user
confirmation.
"""
from __future__ import annotations

import json
from typing import Any

import yaml

from .provenance import Candidate, PRIORITY_STRUCTURED

MAX_CONFIG_BYTES = 512 * 1024
MAX_JSON_DEPTH = 12
MAX_LIST_ITEMS = 200

DIRECT_DEFINITION_KEYS = {
    "name": "definition.name",
    "title": "definition.name",
    "background": "definition.background",
    "question": "definition.question",
    "research_question": "definition.question",
    "objectives": "definition.objectives",
    "goals": "definition.objectives",
    "deliverables": "definition.deliverables",
    "scope": "definition.scope",
    "constraints": "definition.constraints",
    "workspace": "definition.workspace",
    "references": "definition.references",
    "description": "definition.description",
}
PROTOCOL_KEYS = {"hypotheses", "routes", "dataset", "baseline", "evaluation", "optimization",
                 "strategy", "risks", "assumptions", "uncertainties", "permissions",
                 "validation", "holdout", "constraints", "input_definition", "output_definition",
                 "decision_protocol", "stop_conditions", "risks", "preparation_requirements"}
RESOURCE_KEYS = {
    "harnesses", "routing_strategy", "execution_profile", "max_concurrency", "token_budget",
    "task_budget", "experiment_budget", "preparation_budget", "wall_time_hours",
    "cpu_budget_cores", "gpu_budget_mib", "memory_budget_gb", "per_experiment_timeout_s",
    "max_retries", "no_progress_threshold", "paid_cost_budget_usd", "stop_conditions",
    "gpu_concurrency", "max_research_branches", "agent_task_timeout", "harness_roles",
}


def _check_depth(value: Any, depth: int = 0) -> None:
    if depth > MAX_JSON_DEPTH:
        raise ValueError(f"配置嵌套超过 {MAX_JSON_DEPTH} 层")
    if isinstance(value, dict):
        for v in value.values():
            _check_depth(v, depth + 1)
    elif isinstance(value, list):
        if len(value) > MAX_LIST_ITEMS:
            raise ValueError(f"配置列表超过 {MAX_LIST_ITEMS} 项")
        for v in value:
            _check_depth(v, depth + 1)


def _candidate(path: str, value: Any, filename: str, note: str = "") -> Candidate:
    return Candidate(
        path=path, value=value, source_type="EXPLICIT", method="structured.file",
        confidence="high", source_file=filename, source_section="structured config",
        source_line_range=None, source_text=None, review_required=False,
        notes=note or f"来自结构化配置文件 {filename}", priority=PRIORITY_STRUCTURED,
    )


def _flatten_into(
    data: dict[str, Any], prefix: str, filename: str, out: list[Candidate],
) -> None:
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict) and value:
            _flatten_into(value, path, filename, out)
        else:
            out.append(_candidate(path, value, filename))


def _normalize_protocol_container(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (protocol_like, resources_like) from a research.yaml document."""
    protocol: dict[str, Any] = {}
    resources: dict[str, Any] = {}
    if isinstance(data.get("definition"), dict):
        protocol["definition"] = data["definition"]
    if isinstance(data.get("research"), dict):
        protocol["research"] = data["research"]
    if isinstance(data.get("protocol"), dict):
        protocol.update(data["protocol"])
    for key, value in data.items():
        if key in {"definition", "research", "protocol", "resources", "schema_version"}:
            continue
        if key in DIRECT_DEFINITION_KEYS:
            protocol.setdefault("definition", {})[key] = value
        elif key in PROTOCOL_KEYS:
            protocol.setdefault("research", {})[key] = value
    if isinstance(data.get("resources"), dict):
        resources = data["resources"]
    for key in RESOURCE_KEYS:
        if key in data:
            resources.setdefault(key, data[key])
    return protocol, resources


def parse_config_file(filename: str, content: str) -> tuple[list[Candidate], list[str]]:
    """Parse one structured file into candidates. Never executes anything."""
    warnings: list[str] = []
    lower = filename.lower()
    if len(content.encode("utf-8")) > MAX_CONFIG_BYTES:
        raise ValueError(f"{filename} 超过 512KB 上限")
    suffix = "." + lower.rsplit(".", 1)[-1]
    if suffix in {".yaml", ".yml"}:
        try:
            data = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            raise ValueError(f"{filename} YAML 解析失败：{str(exc)[:240]}") from exc
        if data is None:
            return [], [f"{filename} 为空配置。"]
        if not isinstance(data, dict):
            return [], [f"{filename} 不是 YAML 对象，已作为源文档保存。"]
    elif suffix == ".json":
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{filename} JSON 解析失败：{str(exc)[:240]}") from exc
        if not isinstance(data, dict):
            return [], [f"{filename} 不是 JSON 对象，已作为源文档保存。"]
    else:
        return [], [f"{filename} 不是支持的结构化配置类型。"]
    _check_depth(data)
    out: list[Candidate] = []
    if lower.startswith("research"):
        if data.get("research_type"):
            out.append(_candidate("definition.research_type", data["research_type"], filename))
        protocol, resources = _normalize_protocol_container(data)
        _flatten_into(protocol, "", filename, out)
        _flatten_into(resources, "resources", filename, out)
    elif lower.startswith("evaluation") or "evaluation_spec" in lower:
        evaluation = data.get("evaluation") if isinstance(data.get("evaluation"), dict) else data
        if isinstance(evaluation, dict):
            _flatten_into({"research": {"evaluation": evaluation}}, "", filename, out)
        for key in ("primary_metric", "direction", "minimum_improvement", "improvement_type"):
            if key in data:
                out.append(_candidate(f"research.evaluation.{'optimization_direction' if key == 'direction' else key}",
                                      data[key], filename))
    elif lower.startswith("dataset") or "manifest" in lower:
        dataset = data.get("dataset") if isinstance(data.get("dataset"), dict) else data
        if isinstance(dataset, dict):
            _flatten_into({"research": {"dataset": dataset}}, "", filename, out)
    elif lower.startswith("resource") or lower.startswith("budget"):
        resources = data.get("resources") if isinstance(data.get("resources"), dict) else data
        if isinstance(resources, dict):
            _flatten_into(resources, "resources", filename, out)
    elif lower.startswith("baseline"):
        baseline = data.get("baseline") if isinstance(data.get("baseline"), dict) else data
        if isinstance(baseline, dict):
            _flatten_into({"research": {"baseline": baseline}}, "", filename, out)
    else:
        # Unknown structured file: keep any top-level known keys, otherwise warn.
        protocol, resources = _normalize_protocol_container(data)
        if protocol or resources:
            _flatten_into(protocol, "", filename, out)
            _flatten_into(resources, "resources", filename, out)
        else:
            warnings.append(f"{filename} 未识别为已知配置文件，已作为源文档保存。")
    return out, warnings