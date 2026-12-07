"""Research definition / protocol schema, defaults and validation.

Validation returns explicit issues instead of silently repairing unsafe values.
Only the fields that later gate a real run are treated as hard errors; missing
external capabilities are reported as warnings at design time and as preflight
failures at execution time.
"""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from typing import Any
from urllib.parse import urlparse

from .types import METRIC_PRESETS, RESEARCH_TYPES, type_profile

PROTOCOL_SCHEMA = "research_protocol.v1"
RESOURCE_SCHEMA = "resource_plan.v1"

METRIC_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
DOC_TYPES = [
    "research.yaml",
    "program.md",
    "research_plan.md",
    "evaluation_spec.yaml",
    "dataset_manifest.json",
    "baseline_spec.md",
    "resource_budget.yaml",
    "research_risks.md",
    "preflight_report.json",
]

ALLOWED_DATASET_KINDS = {"synthetic", "local", "public", "builtin"}
ALLOWED_BASELINE_KINDS = {"builtin", "script", "command", "repo", "none"}
ALLOWED_METRIC_DIRECTIONS = {"maximize", "minimize"}
ALLOWED_METRIC_ROLES = {"primary", "secondary"}
ALLOWED_IMPROVEMENT_TYPES = {"absolute", "relative"}
ALLOWED_STAT_METHODS = {"none", "paired_bootstrap", "bootstrap", "ci", "wilcoxon"}
ALLOWED_CONSTRAINT_OPS = {"<=", "<", ">=", ">", "=="}
ALLOWED_EXECUTION_PROFILES = {"cpu_only", "harness_intensive", "gpu_intensive"}
ALLOWED_ROUTING = {"capability_aware", "round_robin", "manual"}
ALLOWED_HARNESSES = {"workbuddy", "qwen_work", "doubao_work"}
EXTERNAL_EVALUATORS = {"llm_judge", "human", "hybrid"}
COMMAND_EVALUATORS = {"command.custom"}


def issue(path: str, code: str, message: str, severity: str = "error") -> dict[str, Any]:
    return {"path": path, "code": code, "message": message, "severity": severity}


def _num(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def default_definition(research_type: str) -> dict[str, Any]:
    return {
        "name": "",
        "background": "",
        "question": "",
        "objectives": [],
        "references": [],
        "deliverables": ["研究报告", "评估协议", "可复现实验记录"],
        "workspace": "",
        "tags": [],
    }


def _evaluator_default(research_type: str) -> dict[str, Any]:
    profile = type_profile(research_type)
    kind = profile["default_evaluator"]
    return {
        "kind": kind,
        "profile": "fixed_rule_router_evaluator_v1" if kind == "builtin.rule_router" else "research_evaluator_v1",
        "command": "",
        "evaluate_py": "",
        "allow_command_execution": False,
        "protected": True,
        "judge": {"mode": "", "rubric": "", "reviewers": 0, "human_spot_check": False},
        "notes": profile["evaluator_notes"],
    }


def _metric_defaults(research_type: str) -> list[dict[str, Any]]:
    return deepcopy(METRIC_PRESETS[research_type])


def default_protocol(research_type: str) -> dict[str, Any]:
    type_profile(research_type)
    metrics = _metric_defaults(research_type)
    primary = next((m["name"] for m in metrics if m["role"] == "primary"), metrics[0]["name"] if metrics else "")
    return {
        "schema_version": PROTOCOL_SCHEMA,
        "research_type": research_type,
        "definition": default_definition(research_type),
        "research": {
            "hypotheses": [],
            "routes": [],
            "dataset": {
                "name": "",
                "kind": "synthetic",
                "path": "",
                "sha256": "",
                "license": "",
                "size": None,
                "generator": "",
                "source": "",
                "split": {"dev": 1200, "holdout": 500},
                "notes": "",
            },
            "baseline": {
                "name": "",
                "kind": "builtin" if type_profile(research_type)["requires_baseline"] else "none",
                "ref": "rule_router_v0" if research_type == "algorithm_optimization" else "",
                "command": "",
                "self_test_command": "",
                "allow_command_execution": False,
                "config": {},
                "description": "",
                "expected": {},
            },
            "evaluation": {
                "evaluator": _evaluator_default(research_type),
                "mode": "single",
                "metrics": metrics,
                "validation": {
                    "method": "paired_bootstrap",
                    "rounds": 160,
                    "confidence": 0.9,
                    "seeds": [11, 29, 47],
                },
                "holdout": {
                    "enabled": True,
                    "once": True,
                    "split": "holdout",
                    "custodian": "trusted_finalizer",
                },
                "constraints": [],
            },
            "optimization": {
                "primary_metric": primary,
                "direction": next((m["direction"] for m in metrics if m["name"] == primary), "maximize"),
                "minimum_improvement": next((m.get("minimum_improvement", 0.01) for m in metrics if m["name"] == primary), 0.01),
                "improvement_type": next((m.get("improvement_type", "absolute") for m in metrics if m["name"] == primary), "absolute"),
            },
            "strategy": {
                "name": "coordinate_search",
                "exploration_ratio": 0.3,
                "max_candidates": 14,
                "notes": "",
            },
            "risks": [],
            "assumptions": [],
            "uncertainties": [],
            "permissions": {
                "agent_may_edit_evaluator": False,
                "agent_may_read_holdout": False,
                "preparation_context_isolated": True,
            },
        },
        "provenance": {
            "planner": "not_generated",
            "generated_at": None,
            "planner_run_id": None,
            "assumptions": [],
            "uncertainties": [],
            "interactions": [],
        },
    }


def default_resources(research_type: str) -> dict[str, Any]:
    profile = type_profile(research_type)
    gpu = 4096 if profile["execution_profile"] == "gpu_intensive" else 0
    return {
        "schema_version": RESOURCE_SCHEMA,
        "harnesses": [
            {"provider": "workbuddy", "enabled": False, "max_concurrency": 1},
            {"provider": "qwen_work", "enabled": profile["execution_profile"] == "harness_intensive", "max_concurrency": 1},
            {"provider": "doubao_work", "enabled": False, "max_concurrency": 1},
        ],
        "routing_strategy": "capability_aware",
        "execution_profile": profile["execution_profile"],
        "max_concurrency": 1,
        "token_budget": None,
        "task_budget": 40,
        "experiment_budget": 12,
        "preparation_budget": {"planner_runs": 4, "experiments": 2, "wall_time_minutes": 30},
        "wall_time_hours": 2,
        "cpu_budget_cores": 4,
        "gpu_budget_mib": gpu,
        "gpu_concurrency": 1 if gpu else 0,
        "memory_budget_gb": 8,
        "per_experiment_timeout_s": 120,
        "max_retries": 2,
        "no_progress_threshold": 4,
        "max_research_branches": 2,
        "total_time_budget": None,
        "agent_task_timeout": 900,
        "paid_cost_budget_usd": 0,
        "stop_conditions": [
            "experiment_budget_exhausted",
            "no_improvement_window",
            "wall_time_exhausted",
            "user_stop",
        ],
    }


def _merge_defaults(default: Any, value: Any) -> Any:
    if isinstance(default, dict) and isinstance(value, dict):
        out = deepcopy(default)
        for key, val in value.items():
            out[key] = _merge_defaults(default.get(key), val) if key in default else val
        return out
    if value is None:
        return deepcopy(default)
    return value


def normalize_protocol(protocol: dict[str, Any] | None, research_type: str) -> dict[str, Any]:
    base = default_protocol(research_type)
    out = _merge_defaults(base, protocol or {})
    out["schema_version"] = PROTOCOL_SCHEMA
    out["research_type"] = research_type
    metrics = out.get("research", {}).get("evaluation", {}).get("metrics")
    if not isinstance(metrics, list) or not metrics:
        out["research"]["evaluation"]["metrics"] = _metric_defaults(research_type)
    for m in out["research"]["evaluation"]["metrics"]:
        m["weight"] = _num(m.get("weight"), 1.0)
        rng = m.get("range")
        if not isinstance(rng, list) or len(rng) != 2:
            m["range"] = [0, 1]
        m["minimum_improvement"] = _num(m.get("minimum_improvement"), 0.0)
        m["hard_constraint"] = bool(m.get("hard_constraint", False))
    return out


def normalize_resources(resources: dict[str, Any] | None, research_type: str) -> dict[str, Any]:
    base = default_resources(research_type)
    out = _merge_defaults(base, resources or {})
    out["schema_version"] = RESOURCE_SCHEMA
    for key in ("max_concurrency", "task_budget", "experiment_budget", "cpu_budget_cores",
                "gpu_budget_mib", "memory_budget_gb", "per_experiment_timeout_s", "max_retries",
                "no_progress_threshold", "gpu_concurrency", "max_research_branches", "agent_task_timeout"):
        out[key] = _int(out.get(key), base[key])
    for key in ("wall_time_hours", "paid_cost_budget_usd"):
        out[key] = _num(out.get(key), base[key])
    if out.get("token_budget") is not None:
        out["token_budget"] = _int(out["token_budget"], 0)
    prep = out.get("preparation_budget") or {}
    out["preparation_budget"] = {
        "planner_runs": _int(prep.get("planner_runs"), 4),
        "experiments": _int(prep.get("experiments"), 2),
        "wall_time_minutes": _int(prep.get("wall_time_minutes"), 30),
    }
    harnesses = out.get("harnesses")
    if not isinstance(harnesses, list):
        out["harnesses"] = base["harnesses"]
    return out


def validate_definition(definition: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    if not isinstance(definition, dict):
        return [issue("definition", "type", "研究定义必须是对象")]
    question = str(definition.get("question", "")).strip()
    if len(question) < 6:
        issues.append(issue("definition.question", "required", "请填写至少 6 个字的研究问题"))
    objectives = definition.get("objectives") or []
    if not isinstance(objectives, list) or not any(str(x).strip() for x in objectives):
        issues.append(issue("definition.objectives", "required", "至少需要一个研究目标"))
    workspace = str(definition.get("workspace", "")).strip().replace("\\", "/")
    if workspace:
        if workspace.startswith("/") or ".." in workspace.split("/") or ":" in workspace.split("/")[0]:
            issues.append(issue("definition.workspace", "unsafe_path", "工作区必须是项目内的相对路径"))
    for i, ref in enumerate(definition.get("references") or []):
        if not isinstance(ref, dict):
            issues.append(issue(f"definition.references[{i}]", "type", "参考资料必须是对象"))
            continue
        url = str(ref.get("url", "")).strip()
        if url:
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"}:
                issues.append(issue(f"definition.references[{i}].url", "url", "参考资料 URL 只允许 http(s)"))
    return issues


def _validate_metric(m: dict[str, Any], path: str) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    if not isinstance(m, dict):
        return [issue(path, "type", "指标必须是对象")]
    name = str(m.get("name", "")).strip()
    if not METRIC_NAME_RE.match(name):
        issues.append(issue(f"{path}.name", "name", "指标名必须以字母开头，只含字母/数字/下划线"))
    if not str(m.get("description", "")).strip():
        issues.append(issue(f"{path}.description", "required", "请填写指标说明"))
    direction = str(m.get("direction", ""))
    if direction not in ALLOWED_METRIC_DIRECTIONS:
        issues.append(issue(f"{path}.direction", "enum", "方向必须是 maximize 或 minimize"))
    role = str(m.get("role", "secondary"))
    if role not in ALLOWED_METRIC_ROLES:
        issues.append(issue(f"{path}.role", "enum", "角色必须是 primary 或 secondary"))
    rng = m.get("range")
    if not isinstance(rng, list) or len(rng) != 2:
        issues.append(issue(f"{path}.range", "range", "值域必须是 [low, high]"))
    else:
        try:
            low, high = float(rng[0]), float(rng[1])
            if low >= high:
                issues.append(issue(f"{path}.range", "range", "值域 low 必须小于 high"))
        except (TypeError, ValueError):
            issues.append(issue(f"{path}.range", "range", "值域必须是数字"))
    weight = _num(m.get("weight"), 1.0)
    if weight < 0 or weight > 10:
        issues.append(issue(f"{path}.weight", "range", "权重必须在 0..10"))
    imp = _num(m.get("minimum_improvement"), 0.0)
    if imp < 0:
        issues.append(issue(f"{path}.minimum_improvement", "range", "最小改进不能为负"))
    imp_type = str(m.get("improvement_type", "absolute"))
    if imp_type not in ALLOWED_IMPROVEMENT_TYPES:
        issues.append(issue(f"{path}.improvement_type", "enum", "改进类型必须是 absolute 或 relative"))
    if imp_type == "relative" and imp > 1:
        issues.append(issue(f"{path}.minimum_improvement", "range", "相对改进应在 0..1"))
    method = str(m.get("statistical_method", "none"))
    if method not in ALLOWED_STAT_METHODS:
        issues.append(issue(f"{path}.statistical_method", "enum", "统计方法不在允许列表"))
    if m.get("hard_constraint"):
        cons = m.get("constraint") or {}
        if not isinstance(cons, dict) or cons.get("op") not in ALLOWED_CONSTRAINT_OPS:
            issues.append(issue(f"{path}.constraint", "required", "硬约束需要 op (<=,<,>=,>,==) 与 value"))
        else:
            try:
                float(cons.get("value"))
            except (TypeError, ValueError):
                issues.append(issue(f"{path}.constraint.value", "range", "硬约束阈值必须是数字"))
    return issues


def validate_protocol(protocol: dict[str, Any], resources: dict[str, Any], research_type: str) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    if research_type not in RESEARCH_TYPES:
        return {"errors": [issue("research_type", "unknown", "未知研究类型")], "warnings": [], "valid": False}
    profile = type_profile(research_type)
    p = normalize_protocol(protocol, research_type)
    r = normalize_resources(resources, research_type)
    definition = p["definition"]
    issues.extend(validate_definition(definition))
    research = p["research"]
    evaluation = research["evaluation"]
    metrics = evaluation.get("metrics") or []
    names: set[str] = set()
    for i, m in enumerate(metrics):
        for x in _validate_metric(m, f"research.evaluation.metrics[{i}]"):
            issues.append(x)
        name = str(m.get("name", ""))
        if name in names:
            issues.append(issue(f"research.evaluation.metrics[{i}].name", "duplicate", f"指标 {name} 重复"))
        names.add(name)
    primary = [m for m in metrics if m.get("role") == "primary"]
    if profile["requires_primary_metric"]:
        if not metrics:
            issues.append(issue("research.evaluation.metrics", "required", "至少需要一个评估指标"))
        elif len(primary) != 1:
            issues.append(issue("research.evaluation.metrics", "primary", "必须恰好有一个主指标"))
    mode = str(evaluation.get("mode", "single"))
    if mode not in {"single", "weighted", "pareto"}:
        issues.append(issue("research.evaluation.mode", "enum", "评估模式必须是 single/weighted/pareto"))
    if mode == "weighted":
        total = sum(_num(m.get("weight"), 0) for m in metrics)
        if abs(total - 1.0) > 0.01:
            issues.append(issue(
                "research.evaluation.metrics.weight", "weight_sum",
                f"加权综合指标权重之和应为 1（当前 {total:.2f}），保存时会按比例归一化",
                "warning",
            ))
    if mode == "pareto" and len([m for m in metrics if _num(m.get("weight"), 1) > 0]) < 2:
        issues.append(issue("research.evaluation.metrics", "pareto", "Pareto 优化至少需要两个目标指标"))
    optimization = research.get("optimization") or {}
    opt_metric = str(optimization.get("primary_metric", ""))
    if profile["requires_primary_metric"]:
        if opt_metric not in names:
            issues.append(issue("research.optimization.primary_metric", "missing", "主指标未在指标列表中定义"))
        else:
            pm = next(m for m in metrics if m.get("name") == opt_metric)
            if str(pm.get("direction")) != str(optimization.get("direction")):
                issues.append(issue("research.optimization.direction", "mismatch", "优化方向必须与主指标方向一致"))
        if _num(optimization.get("minimum_improvement"), 0) <= 0:
            issues.append(issue("research.optimization.minimum_improvement", "range", "最小改进阈值必须大于 0"))
    hypotheses = research.get("hypotheses") or []
    if not profile["allows_open_ended"]:
        valid_hyp = [h for h in hypotheses if isinstance(h, dict) and str(h.get("statement", "")).strip()]
        if not valid_hyp:
            issues.append(issue("research.hypotheses", "required", "至少需要一个研究假设"))
        for i, h in enumerate(hypotheses):
            if isinstance(h, dict) and not str(h.get("falsification", "")).strip():
                issues.append(issue(f"research.hypotheses[{i}].falsification", "required", "每个假设都需要可证伪标准"))
        if not any(str(r0.get("name", "")).strip() for r0 in (research.get("routes") or []) if isinstance(r0, dict)):
            issues.append(issue("research.routes", "required", "至少需要一条研究路线"))
    dataset = research.get("dataset") or {}
    if not str(dataset.get("name", "")).strip():
        issues.append(issue("research.dataset.name", "required", "请填写数据集名称"))
    kind = str(dataset.get("kind", ""))
    if kind not in ALLOWED_DATASET_KINDS:
        issues.append(issue("research.dataset.kind", "enum", "数据集类型不在允许列表"))
    if kind in {"local", "public"} and not str(dataset.get("path", "")).strip():
        issues.append(issue("research.dataset.path", "required", "本地/公开数据集必须提供已下载的数据路径"))
    if kind in {"local", "public"} and not str(dataset.get("sha256", "")).strip():
        issues.append(issue("research.dataset.sha256", "checksum", "请提供数据集 SHA-256 以便完整性校验", "warning"))
    if kind == "public" and not str(dataset.get("license", "")).strip():
        issues.append(issue("research.dataset.license", "license", "公开数据集必须记录授权许可", "warning"))
    baseline = research.get("baseline") or {}
    if profile["requires_baseline"]:
        if not str(baseline.get("name", "")).strip():
            issues.append(issue("research.baseline.name", "required", "请填写 Baseline 名称"))
        if str(baseline.get("kind", "")) not in ALLOWED_BASELINE_KINDS:
            issues.append(issue("research.baseline.kind", "enum", "Baseline 类型不在允许列表"))
        if baseline.get("kind") == "builtin" and baseline.get("ref") not in {"rule_router_v0", ""}:
            issues.append(issue("research.baseline.ref", "unsupported", "当前内置 Baseline 仅支持 rule_router_v0"))
        if baseline.get("kind") in {"command", "script"} and not str(baseline.get("command", "")).strip():
            issues.append(issue("research.baseline.command", "required", "自定义 Baseline 需要可执行命令"))
        if baseline.get("kind") in {"command", "script"} and not str(baseline.get("self_test_command", "")).strip():
            issues.append(issue(
                "research.baseline.self_test_command", "self_test",
                "自定义 Baseline 需要 self_test_command 供预检执行", "warning",
            ))
    evaluator = evaluation.get("evaluator") or {}
    ev_kind = str(evaluator.get("kind", ""))
    if ev_kind not in {
        "builtin.rule_router", "builtin.classification", "builtin.evidence_check",
        "command.custom", "llm_judge", "human", "hybrid",
    }:
        issues.append(issue("research.evaluation.evaluator.kind", "enum", "Evaluator 类型不在允许列表"))
    if not bool(evaluator.get("protected", True)):
        issues.append(issue("research.evaluation.evaluator.protected", "permission", "正式研究的 Evaluator 必须受保护"))
    if ev_kind in COMMAND_EVALUATORS:
        command = str(evaluator.get("command", "")).strip()
        evaluate_py = str(evaluator.get("evaluate_py", "")).strip()
        if not command and not evaluate_py:
            issues.append(issue("research.evaluation.evaluator.command", "required", "自定义 Evaluator 需要 command 或 evaluate.py"))
        if not bool(evaluator.get("allow_command_execution")):
            issues.append(issue("research.evaluation.evaluator.allow_command_execution", "permission", "运行自定义评估命令需要显式授权"))
    if ev_kind in EXTERNAL_EVALUATORS:
        issues.append(issue(
            "research.evaluation.evaluator.kind", "external_channel",
            "LLM-as-a-Judge / Human / Hybrid 评审通道当前未完成能力验证；协议可保存，但预检会阻塞正式运行",
            "warning",
        ))
    validation = evaluation.get("validation") or {}
    if str(validation.get("method", "")) not in ALLOWED_STAT_METHODS:
        issues.append(issue("research.evaluation.validation.method", "enum", "统计验证方法不在允许列表"))
    if not 20 <= _int(validation.get("rounds"), 0) <= 2000:
        issues.append(issue("research.evaluation.validation.rounds", "range", "Bootstrap 轮数应在 20..2000"))
    if not 0.5 <= _num(validation.get("confidence"), 0) <= 0.999:
        issues.append(issue("research.evaluation.validation.confidence", "range", "置信度应在 0.5..0.999"))
    if not (validation.get("seeds") or []):
        issues.append(issue("research.evaluation.validation.seeds", "required", "至少需要一个验证种子"))
    holdout = evaluation.get("holdout") or {}
    if holdout.get("enabled") and not holdout.get("once", True):
        issues.append(issue("research.evaluation.holdout.once", "policy", "Holdout 必须只评估一次"))
    if holdout.get("enabled") and str(holdout.get("custodian", "")) != "trusted_finalizer":
        issues.append(issue("research.evaluation.holdout.custodian", "policy", "Holdout 必须由受信任的 finalizer 保管"))
    constraints = evaluation.get("constraints") or []
    for i, c in enumerate(constraints):
        if not isinstance(c, dict):
            issues.append(issue(f"research.evaluation.constraints[{i}]", "type", "约束必须是对象"))
            continue
        if str(c.get("op", "")) not in ALLOWED_CONSTRAINT_OPS:
            issues.append(issue(f"research.evaluation.constraints[{i}].op", "enum", "约束运算符不在允许列表"))
        try:
            float(c.get("value"))
        except (TypeError, ValueError):
            issues.append(issue(f"research.evaluation.constraints[{i}].value", "range", "约束阈值必须是数字"))
        if c.get("metric") and c.get("metric") not in names:
            issues.append(issue(f"research.evaluation.constraints[{i}].metric", "unknown", "约束引用了未定义的指标", "warning"))
    permissions = research.get("permissions") or {}
    if permissions.get("agent_may_edit_evaluator"):
        issues.append(issue("research.permissions.agent_may_edit_evaluator", "policy", "研究 Agent 不得修改 Evaluator"))
    if permissions.get("agent_may_read_holdout"):
        issues.append(issue("research.permissions.agent_may_read_holdout", "policy", "研究 Agent 不得访问 Holdout 标签"))
    if r["experiment_budget"] < 1:
        issues.append(issue("resources.experiment_budget", "range", "实验预算至少为 1"))
    if r["experiment_budget"] > 200:
        issues.append(issue("resources.experiment_budget", "range", "实验预算上限为 200"))
    if r["task_budget"] < 0 or r["task_budget"] > 5000:
        issues.append(issue("resources.task_budget", "range", "任务预算应在 0..5000"))
    if not 0.1 <= r["wall_time_hours"] <= 720:
        issues.append(issue("resources.wall_time_hours", "range", "墙钟预算应在 0.1..720 小时"))
    if r["max_concurrency"] < 1 or r["max_concurrency"] > 16:
        issues.append(issue("resources.max_concurrency", "range", "最大并发应在 1..16"))
    if r["execution_profile"] not in ALLOWED_EXECUTION_PROFILES:
        issues.append(issue("resources.execution_profile", "enum", "执行模式不在允许列表"))
    if r["routing_strategy"] not in ALLOWED_ROUTING:
        issues.append(issue("resources.routing_strategy", "enum", "Harness 路由策略不在允许列表"))
    if r["gpu_budget_mib"] < 0:
        issues.append(issue("resources.gpu_budget_mib", "range", "GPU 预算不能为负"))
    if r["gpu_budget_mib"] > 0 and r["max_concurrency"] != 1:
        issues.append(issue("resources.max_concurrency", "gpu_serial", "单 GPU 环境 GPU 任务必须串行（并发=1）"))
    if research_type == "model_optimization" and r["gpu_budget_mib"] < 512:
        issues.append(issue("resources.gpu_budget_mib", "gpu_required", "模型优化需要至少 512 MiB GPU 预算"))
    if r["per_experiment_timeout_s"] < 10 or r["per_experiment_timeout_s"] > 86400:
        issues.append(issue("resources.per_experiment_timeout_s", "range", "单轮超时应在 10..86400 秒"))
    if r["max_retries"] < 0 or r["max_retries"] > 10:
        issues.append(issue("resources.max_retries", "range", "失败重试次数应在 0..10"))
    if r["no_progress_threshold"] < 1:
        issues.append(issue("resources.no_progress_threshold", "range", "连续无改进阈值至少为 1"))
    if not r.get("stop_conditions"):
        issues.append(issue("resources.stop_conditions", "required", "至少需要一个停止条件"))
    enabled_harnesses = [h for h in r.get("harnesses", []) if isinstance(h, dict) and h.get("enabled")]
    for h in r.get("harnesses", []):
        if not isinstance(h, dict) or h.get("provider") not in ALLOWED_HARNESSES:
            issues.append(issue("resources.harnesses", "enum", "Harness provider 不在允许列表"))
            break
    if r["execution_profile"] == "harness_intensive" and not enabled_harnesses:
        issues.append(issue(
            "resources.harnesses", "harness_required",
            "Harness 密集型研究需要至少启用一个已验证 Harness；未验证时预检会阻塞",
            "warning",
        ))
    prep = r["preparation_budget"]
    if prep["planner_runs"] < 0 or prep["planner_runs"] > 20:
        issues.append(issue("resources.preparation_budget.planner_runs", "range", "准备阶段 Planner 次数应在 0..20"))
    if prep["experiments"] < 0 or prep["experiments"] > 20:
        issues.append(issue("resources.preparation_budget.experiments", "range", "准备阶段实验预算应在 0..20"))
    errors = [x for x in issues if x["severity"] == "error"]
    warnings = [x for x in issues if x["severity"] != "error"]
    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "protocol": p,
        "resources": r,
        "summary": {
            "research_type": research_type,
            "metrics": len(metrics),
            "mode": mode,
            "primary_metric": opt_metric,
            "experiment_budget": r["experiment_budget"],
            "gpu_budget_mib": r["gpu_budget_mib"],
        },
    }


def canonical_protocol(protocol: dict[str, Any], resources: dict[str, Any]) -> dict[str, Any]:
    p = deepcopy(protocol)
    r = deepcopy(resources)
    provenance = p.get("provenance") or {}
    provenance.pop("generated_at", None)
    provenance.pop("interactions", None)
    p["provenance"] = provenance
    return {"protocol": p, "resources": r}


def protocol_hash(protocol: dict[str, Any], resources: dict[str, Any]) -> str:
    payload = json.dumps(canonical_protocol(protocol, resources), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def merge_plan_into_protocol(
    current: dict[str, Any],
    plan: dict[str, Any],
    research_type: str,
    *,
    run_id: str | None = None,
    mode: str = "deterministic",
) -> dict[str, Any]:
    """Apply a validated planner plan without trusting free-form fields."""
    p = normalize_protocol(current, research_type)
    research = p["research"]
    for key in ("hypotheses", "routes", "risks", "assumptions", "uncertainties"):
        if isinstance(plan.get(key), list) and plan[key]:
            research[key] = plan[key]
    for key in ("dataset", "baseline", "strategy"):
        if isinstance(plan.get(key), dict) and plan[key]:
            research[key] = {**(research.get(key) or {}), **plan[key]}
    if isinstance(plan.get("evaluation"), dict) and plan["evaluation"]:
        ev = plan["evaluation"]
        if isinstance(ev.get("metrics"), list) and ev["metrics"]:
            research["evaluation"]["metrics"] = ev["metrics"]
        for key in ("mode", "validation", "holdout", "constraints", "evaluator"):
            if key in ev and ev[key] not in (None, "", []):
                if isinstance(ev[key], dict):
                    research["evaluation"][key] = {**(research["evaluation"].get(key) or {}), **ev[key]}
                else:
                    research["evaluation"][key] = ev[key]
    if isinstance(plan.get("optimization"), dict) and plan["optimization"]:
        research["optimization"] = {**research["optimization"], **plan["optimization"]}
    if isinstance(plan.get("definition"), dict):
        for key in ("background", "question", "objectives", "deliverables", "references"):
            if plan["definition"].get(key):
                p["definition"][key] = plan["definition"][key]
    provenance = p.get("provenance") or {}
    provenance["planner"] = mode
    provenance["planner_run_id"] = run_id
    provenance["assumptions"] = research.get("assumptions") or []
    provenance["uncertainties"] = research.get("uncertainties") or []
    p["provenance"] = provenance
    return p


def metric_by_name(protocol: dict[str, Any], name: str) -> dict[str, Any] | None:
    for m in ((protocol.get("research") or {}).get("evaluation") or {}).get("metrics") or []:
        if m.get("name") == name:
            return m
    return None