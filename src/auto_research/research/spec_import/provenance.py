"""Field provenance and the field registry used by the import review UI.

Every value that can influence the generated research protocol has a registry
entry.  The registry is also the checklist used for missing-field resolution.
Confidence is a review aid only; it is not a calibrated probability.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SOURCE_TYPES = {"EXPLICIT", "DERIVED", "INFERRED", "DEFAULT", "MISSING", "CONFLICT"}
PRIORITY_USER = 0
PRIORITY_CONFIRMED = 1
PRIORITY_STRUCTURED = 2
PRIORITY_EXPLICIT = 3
PRIORITY_DERIVED = 4
PRIORITY_INFERRED = 5
PRIORITY_DEFAULT = 6

SOURCE_PRIORITY = {
    "USER_EDIT": PRIORITY_USER,
    "USER_CONFIRMED": PRIORITY_CONFIRMED,
    "STRUCTURED_CONFIG": PRIORITY_STRUCTURED,
    "EXPLICIT": PRIORITY_EXPLICIT,
    "DERIVED": PRIORITY_DERIVED,
    "INFERRED": PRIORITY_INFERRED,
    "DEFAULT": PRIORITY_DEFAULT,
}

# Fields that must never be silently overwritten by a lower-priority source.
PROTECTED_FIELDS = {
    "definition.name",
    "definition.question",
    "definition.objectives",
    "definition.deliverables",
    "research.optimization.primary_metric",
    "research.optimization.direction",
    "research.optimization.minimum_improvement",
    "research.optimization.improvement_type",
    "research.evaluation.metrics",
    "research.evaluation.mode",
    "research.evaluation.validation",
    "research.evaluation.holdout",
    "research.evaluation.constraints",
    "research.evaluation.evaluator.kind",
    "research.dataset.split",
    "research.dataset.sha256",
    "resources.gpu_budget_mib",
    "resources.experiment_budget",
    "resources.wall_time_hours",
    "resources.token_budget",
    "resources.permissions",
}

# Scientific fields whose value changes the meaning of the research.  A value
# for these fields must be explicit, derived from the document, or supplied by
# an Agent with a verbatim source quote and reviewed before freeze.
SCIENTIFIC_FIELDS = frozenset({
    "definition.research_type",
    "definition.question",
    "definition.objectives",
    "research.evaluation.primary_metric",
    "research.evaluation.optimization_direction",
    "research.evaluation.minimum_improvement",
    "research.evaluation.metrics",
    "research.evaluation.evaluator.kind",
    "research.dataset.name",
    "research.dataset.kind",
    "research.dataset.split",
    "research.baseline.name",
    "research.baseline.kind",
})

# The merge layer maps evaluation.* to optimization.* for conflict grouping.
SCIENTIFIC_ALIASES = frozenset({
    "research.optimization.primary_metric",
    "research.optimization.direction",
    "research.optimization.minimum_improvement",
})

# Fields that already have structural required-field checks in validate_protocol.
SCIENTIFIC_GATE_FIELDS = frozenset({
    "definition.research_type",
    "research.evaluation.primary_metric",
    "research.evaluation.optimization_direction",
    "research.evaluation.minimum_improvement",
    "research.evaluation.metrics",
    "research.evaluation.evaluator.kind",
    "research.dataset.kind",
    "research.dataset.split",
    "research.baseline.kind",
})


def is_scientific_field(path: str) -> bool:
    return path in SCIENTIFIC_FIELDS or path in SCIENTIFIC_ALIASES


@dataclass
class Candidate:
    path: str
    value: Any
    source_type: str = "EXPLICIT"
    method: str = ""
    confidence: str = "medium"
    source_file: str | None = None
    source_section: str | None = None
    source_line_range: tuple[int, int] | None = None
    source_text: str | None = None
    review_required: bool = False
    notes: str = ""
    priority: int = PRIORITY_EXPLICIT

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "value": self.value,
            "source_type": self.source_type,
            "method": self.method,
            "confidence": self.confidence,
            "source_file": self.source_file,
            "source_section": self.source_section,
            "source_line_range": list(self.source_line_range) if self.source_line_range else None,
            "source_text": (self.source_text or "")[:2000] or None,
            "review_required": self.review_required,
            "notes": self.notes,
            "priority": self.priority,
        }


@dataclass
class FieldSpec:
    path: str
    label: str
    group: str
    kind: str = "scalar"  # scalar, list, object, metric, specialist
    optional: bool = False
    defaultable: bool = False
    note: str = ""


FIELD_REGISTRY: list[FieldSpec] = [
    # 7.1 Research definition
    FieldSpec("definition.name", "项目名称", "研究定义"),
    FieldSpec("definition.research_type", "研究类型", "研究定义"),
    FieldSpec("definition.question", "研究问题", "研究定义"),
    FieldSpec("definition.background", "研究背景", "研究定义"),
    FieldSpec("definition.description", "研究描述", "研究定义", optional=True),
    FieldSpec("definition.objectives", "研究目标", "研究定义", kind="list"),
    FieldSpec("definition.scope", "研究范围", "研究定义", optional=True),
    FieldSpec("definition.constraints", "研究约束", "研究定义", kind="list", optional=True),
    FieldSpec("definition.workspace", "工作区", "研究定义", optional=True, defaultable=True),
    FieldSpec("definition.deliverables", "预期交付物", "研究定义", kind="list"),
    # 7.2 Research protocol
    FieldSpec("research.hypotheses", "研究假设", "研究协议", kind="list"),
    FieldSpec("research.routes", "研究路线", "研究协议", kind="list"),
    FieldSpec("research.strategy", "研究策略", "研究协议", kind="object", optional=True),
    FieldSpec("research.experiment_strategy", "实验策略", "研究协议", optional=True),
    FieldSpec("research.input_definition", "输入定义", "研究协议", optional=True),
    FieldSpec("research.output_definition", "输出定义", "研究协议", optional=True),
    FieldSpec("research.baseline_specification", "Baseline 规范", "研究协议", optional=True),
    FieldSpec("research.dataset_specification", "数据集规范", "研究协议", optional=True),
    FieldSpec("research.evaluation_specification", "评估规范", "研究协议", optional=True),
    FieldSpec("research.validation_protocol", "验证协议", "研究协议", optional=True),
    FieldSpec("research.holdout_protocol", "留出协议", "研究协议", optional=True),
    FieldSpec("research.decision_protocol", "决策协议", "研究协议", optional=True),
    # 7.3 Dataset
    FieldSpec("research.dataset.name", "数据集名称", "数据集"),
    FieldSpec("research.dataset.source", "数据来源", "数据集", optional=True),
    FieldSpec("research.dataset.path", "数据集路径", "数据集", optional=True),
    FieldSpec("research.dataset.kind", "数据集类型", "数据集"),
    FieldSpec("research.dataset.size", "数据集规模", "数据集", optional=True),
    FieldSpec("research.dataset.generator", "数据生成器", "数据集", optional=True),
    FieldSpec("research.dataset.split", "数据划分", "数据集", kind="object"),
    FieldSpec("research.dataset.development_set_size", "开发集规模", "数据集", optional=True),
    FieldSpec("research.dataset.validation_set_size", "验证集规模", "数据集", optional=True),
    FieldSpec("research.dataset.holdout_set_size", "留出集规模", "数据集", optional=True),
    FieldSpec("research.dataset.split_strategy", "划分策略", "数据集", optional=True, defaultable=True),
    FieldSpec("research.dataset.random_seed", "随机种子", "数据集", optional=True),
    FieldSpec("research.dataset.version", "数据集版本", "数据集", optional=True),
    FieldSpec("research.dataset.constraints", "数据集约束", "数据集", kind="list", optional=True),
    FieldSpec("research.dataset.license", "数据许可", "数据集", optional=True),
    FieldSpec("research.dataset.sha256", "数据指纹", "数据集", optional=True),
    FieldSpec("research.dataset.notes", "数据集备注", "数据集", optional=True),
    # 7.4 Baseline
    FieldSpec("research.baseline.name", "Baseline 名称", "Baseline"),
    FieldSpec("research.baseline.kind", "Baseline 类型", "Baseline"),
    FieldSpec("research.baseline.ref", "Baseline 引用", "Baseline", optional=True),
    FieldSpec("research.baseline.path", "Baseline 路径", "Baseline", optional=True),
    FieldSpec("research.baseline.algorithm", "Baseline 算法", "Baseline", optional=True),
    FieldSpec("research.baseline.entrypoint", "Baseline 入口", "Baseline", optional=True),
    FieldSpec("research.baseline.command", "Baseline 命令", "Baseline", optional=True),
    FieldSpec("research.baseline.generation_requirements", "Baseline 构建要求", "Baseline", kind="list", optional=True),
    FieldSpec("research.baseline.validation_requirements", "Baseline 验证要求", "Baseline", kind="list", optional=True),
    FieldSpec("research.baseline.description", "Baseline 说明", "Baseline", optional=True),
    # 7.5 Evaluation
    FieldSpec("research.evaluation.evaluator.kind", "Evaluator 类型", "评估协议"),
    FieldSpec("research.evaluation.evaluator.path", "Evaluator 路径", "评估协议", optional=True),
    FieldSpec("research.evaluation.evaluator.command", "评估命令", "评估协议", optional=True),
    FieldSpec("research.evaluation.mode", "评估模式", "评估协议", defaultable=True),
    FieldSpec("research.evaluation.metrics", "评估指标与权重", "评估协议", kind="list"),
    FieldSpec("research.evaluation.primary_metric", "主指标", "评估协议"),
    FieldSpec("research.evaluation.secondary_metrics", "辅指标", "评估协议", kind="list", optional=True),
    FieldSpec("research.evaluation.metric_description", "指标说明", "评估协议", optional=True),
    FieldSpec("research.evaluation.metric_range", "指标范围", "评估协议"),
    FieldSpec("research.evaluation.metric_unit", "指标单位", "评估协议", optional=True),
    FieldSpec("research.evaluation.optimization_direction", "优化方向", "评估协议"),
    FieldSpec("research.evaluation.metric_weights", "指标权重", "评估协议", kind="list"),
    FieldSpec("research.evaluation.aggregation_method", "聚合方法", "评估协议", optional=True, defaultable=True),
    FieldSpec("research.evaluation.minimum_improvement", "最小改进阈值", "评估协议"),
    FieldSpec("research.evaluation.improvement_type", "改进类型", "评估协议"),
    FieldSpec("research.evaluation.hard_constraints", "硬约束", "评估协议", kind="list", optional=True),
    FieldSpec("research.evaluation.statistical_validation", "统计验证", "评估协议", optional=True, defaultable=True),
    FieldSpec("research.evaluation.evaluation_protection", "评估保护", "评估协议", optional=True, defaultable=True),
    FieldSpec("research.evaluation.holdout_protection", "留出保护", "评估协议", optional=True, defaultable=True),
    # 7.6 Resources
    FieldSpec("resources.harnesses", "Harness", "资源预算", kind="list"),
    FieldSpec("resources.harness_roles", "Harness 角色", "资源预算", kind="object", optional=True),
    FieldSpec("resources.routing_strategy", "路由策略", "资源预算", defaultable=True),
    FieldSpec("resources.max_concurrency", "Harness 并发", "资源预算", defaultable=True),
    FieldSpec("resources.gpu_budget_mib", "GPU 预算", "资源预算"),
    FieldSpec("resources.gpu_concurrency", "GPU 并发", "资源预算", optional=True),
    FieldSpec("resources.cpu_budget_cores", "CPU 预算", "资源预算", defaultable=True),
    FieldSpec("resources.memory_budget_gb", "内存预算", "资源预算", defaultable=True),
    FieldSpec("resources.token_budget", "Token 预算", "资源预算", optional=True),
    FieldSpec("resources.task_budget", "任务预算", "资源预算", defaultable=True),
    FieldSpec("resources.experiment_budget", "实验预算", "资源预算"),
    FieldSpec("resources.preparation_budget", "准备时间预算", "资源预算", kind="object"),
    FieldSpec("resources.wall_time_hours", "正式研究时间", "资源预算"),
    FieldSpec("resources.total_time_budget", "总时间预算", "资源预算", optional=True),
    FieldSpec("resources.max_research_branches", "最大研究分支", "资源预算", optional=True),
    FieldSpec("resources.per_experiment_timeout_s", "单次实验超时", "资源预算"),
    FieldSpec("resources.agent_task_timeout", "Agent 任务超时", "资源预算", optional=True),
    FieldSpec("resources.max_retries", "最大重试", "资源预算", defaultable=True),
    # 7.7 Stop conditions
    FieldSpec("research.stop_conditions.target_metric", "目标指标", "停止条件", optional=True),
    FieldSpec("research.stop_conditions.target_improvement", "目标提升", "停止条件", optional=True),
    FieldSpec("research.stop_conditions.maximum_iterations", "最大迭代", "停止条件", optional=True),
    FieldSpec("research.stop_conditions.maximum_runtime", "最大运行时间", "停止条件", optional=True),
    FieldSpec("research.stop_conditions.maximum_token_usage", "最大 Token 用量", "停止条件", optional=True),
    FieldSpec("research.stop_conditions.stagnation_threshold", "停滞阈值", "停止条件", optional=True),
    FieldSpec("research.stop_conditions.early_stopping_strategy", "早停策略", "停止条件", optional=True),
    FieldSpec("research.stop_conditions.research_review_conditions", "复审条件", "停止条件", kind="list", optional=True),
    FieldSpec("resources.stop_conditions", "停止条件列表", "停止条件", kind="list"),
    # 7.8 Deliverables (registered individually by extractor; this is the fallback)
    FieldSpec("definition.artifacts", "自定义交付物", "交付物", kind="list", optional=True),
    # preparation / risks / rules
    FieldSpec("research.preparation_requirements", "研究准备要求", "准备与风险", kind="list", optional=True),
    FieldSpec("research.risks", "研究风险", "准备与风险", kind="list", optional=True),
    FieldSpec("research.assumptions", "研究假设前提", "准备与风险", kind="list", optional=True),
    FieldSpec("research.uncertainties", "不确定性", "准备与风险", kind="list", optional=True),
    FieldSpec("research.rules", "正式研究规则", "准备与风险", kind="list", optional=True),
    FieldSpec("definition.acceptance_criteria", "平台验收标准", "准备与风险", kind="list", optional=True),
]

FIELD_BY_PATH = {f.path: f for f in FIELD_REGISTRY}
PROJECTION_PATHS = {
    "research.dataset_specification",
    "research.baseline_specification",
    "research.evaluation_specification",
    "research.validation_protocol",
    "research.holdout_protocol",
    "research.experiment_strategy",
    "research.decision_protocol",
    "research.evaluation.primary_metric",
    "research.evaluation.metric_range",
    "research.evaluation.metric_unit",
    "research.evaluation.metric_description",
    "research.evaluation.metric_weights",
    "research.evaluation.secondary_metrics",
    "research.evaluation.hard_constraints",
    "research.evaluation.statistical_validation",
    "research.evaluation.evaluation_protection",
    "research.evaluation.holdout_protection",
    "research.dataset.development_set_size",
    "research.dataset.validation_set_size",
    "research.dataset.holdout_set_size",
}


@dataclass
class ProvenanceTracker:
    rows: dict[str, dict[str, Any]] = field(default_factory=dict)
    extra: list[dict[str, Any]] = field(default_factory=list)

    def _base(self, path: str) -> dict[str, Any]:
        spec = FIELD_BY_PATH.get(path)
        return {
            "field_path": path,
            "label": spec.label if spec else path.split(".")[-1],
            "group": spec.group if spec else "其他",
            "extracted_value": None,
            "source_file": None,
            "source_section": None,
            "source_line_range": None,
            "source_text": None,
            "extraction_method": "missing",
            "source_type": "MISSING",
            "confidence_level": "unknown",
            "review_required": bool(spec and not spec.optional) if spec else False,
            "validation_status": "unknown",
            "notes": "",
        }

    def set(self, candidate: Candidate, *, validation_status: str = "valid") -> None:
        row = self._base(candidate.path)
        row.update({
            "extracted_value": candidate.value,
            "source_file": candidate.source_file,
            "source_section": candidate.source_section,
            "source_line_range": list(candidate.source_line_range) if candidate.source_line_range else None,
            "source_text": (candidate.source_text or "")[:2000] or None,
            "extraction_method": candidate.method or candidate.source_type.lower(),
            "source_type": candidate.source_type,
            "confidence_level": candidate.confidence,
            "review_required": candidate.review_required or row["review_required"],
            "validation_status": validation_status,
            "notes": candidate.notes,
        })
        self.rows[candidate.path] = row

    def mark_missing(self, path: str, note: str = "") -> None:
        row = self._base(path)
        row["notes"] = note
        self.rows[path] = row

    def mark_default(self, path: str, value: Any, note: str = "") -> None:
        candidate = Candidate(
            path=path, value=value, source_type="DEFAULT", method="default.template",
            confidence="high", review_required=False, notes=note or "系统默认值", priority=PRIORITY_DEFAULT,
        )
        self.set(candidate)

    def add_row(self, row: dict[str, Any]) -> None:
        base = self._base(row["field_path"])
        base.update(row)
        self.extra.append(base)

    def all_rows(self) -> list[dict[str, Any]]:
        rows = list(self.rows.values()) + self.extra
        order = {f.path: i for i, f in enumerate(FIELD_REGISTRY)}
        rows.sort(key=lambda r: (order.get(r["field_path"], 999), r["field_path"]))
        return rows


def get_registry_value(protocol: dict[str, Any], resources: dict[str, Any], path: str) -> Any:
    """Read a registry field from its canonical location in the protocol.

    Several review fields are projections of one protocol value (for example
    ``research.evaluation.primary_metric`` is stored under
    ``research.optimization.primary_metric``).  The review UI still needs a
    value for every registry row, so this helper centralises the mapping.
    """
    if path.startswith("resources."):
        return get_path(resources, path.split(".", 1)[1])
    research = protocol.get("research") or {}
    evaluation = research.get("evaluation") or {}
    optimization = research.get("optimization") or {}
    dataset = research.get("dataset") or {}
    baseline = research.get("baseline") or {}
    metrics = evaluation.get("metrics") or []
    primary_name = str(optimization.get("primary_metric") or "")
    primary = next((m for m in metrics if m.get("name") == primary_name), None)
    mapping = {
        "definition.research_type": protocol.get("research_type"),
        "research.dataset_specification": dataset,
        "research.baseline_specification": baseline,
        "research.evaluation_specification": evaluation,
        "research.validation_protocol": evaluation.get("validation"),
        "research.holdout_protocol": evaluation.get("holdout"),
        "research.experiment_strategy": research.get("strategy"),
        "research.decision_protocol": (
            f"当 {optimization.get('primary_metric')} 在冻结评估协议下改善 ≥ "
            f"{optimization.get('minimum_improvement')} ({optimization.get('improvement_type')}) "
            "且满足全部硬约束时接受候选；否则记录负结果。"
            if optimization.get("primary_metric") else None
        ),
        "research.evaluation.primary_metric": optimization.get("primary_metric"),
        "research.evaluation.optimization_direction": optimization.get("direction"),
        "research.evaluation.minimum_improvement": optimization.get("minimum_improvement"),
        "research.evaluation.improvement_type": optimization.get("improvement_type"),
        "research.evaluation.metric_range": (primary or {}).get("range"),
        "research.evaluation.metric_unit": (primary or {}).get("unit"),
        "research.evaluation.metric_description": (primary or {}).get("description"),
        "research.evaluation.metric_weights": {m.get("name"): m.get("weight") for m in metrics} if metrics else None,
        "research.evaluation.secondary_metrics": [
            {"name": m.get("name"), "weight": m.get("weight")} for m in metrics if m is not primary
        ] if metrics else None,
        "research.evaluation.hard_constraints": evaluation.get("constraints"),
        "research.evaluation.statistical_validation": evaluation.get("validation"),
        "research.evaluation.evaluation_protection": (evaluation.get("evaluator") or {}).get("protected"),
        "research.evaluation.holdout_protection": (evaluation.get("holdout") or {}).get("once"),
        "research.dataset.development_set_size": (dataset.get("split") or {}).get("dev"),
        "research.dataset.validation_set_size": (dataset.get("split") or {}).get("validation"),
        "research.dataset.holdout_set_size": (dataset.get("split") or {}).get("holdout"),
        "research.stop_conditions": research.get("stop_conditions"),
    }
    if path in mapping:
        return mapping[path]
    return get_path(protocol, path)


def get_path(data: Any, path: str) -> Any:
    cur = data
    for part in _split_path(path):
        if isinstance(part, int):
            if not isinstance(cur, list) or part >= len(cur):
                return None
            cur = cur[part]
        else:
            if not isinstance(cur, dict):
                return None
            cur = cur.get(part)
    return cur


def _split_path(path: str) -> list[str | int]:
    parts: list[str | int] = []
    for chunk in str(path).split("."):
        while "[" in chunk and chunk.endswith("]"):
            name, _, idx = chunk.partition("[")
            if name:
                parts.append(name)
            try:
                parts.append(int(idx[:-1]))
            except ValueError:
                parts.append(idx[:-1])
            chunk = ""
            break
        if chunk:
            parts.append(chunk)
    return parts


def set_path(data: dict[str, Any], path: str, value: Any) -> None:
    parts = _split_path(path)
    if not parts:
        return
    cur: Any = data
    for i, part in enumerate(parts[:-1]):
        nxt = parts[i + 1]
        if isinstance(part, int):
            if not isinstance(cur, list):
                return
            while len(cur) <= part:
                cur.append({} if not isinstance(nxt, int) else None)
            if cur[part] is None:
                cur[part] = [] if isinstance(nxt, int) else {}
            cur = cur[part]
        else:
            if not isinstance(cur, dict):
                return
            if part not in cur or cur[part] is None:
                cur[part] = [] if isinstance(nxt, int) else {}
            cur = cur[part]
    last = parts[-1]
    if isinstance(last, int):
        if isinstance(cur, list):
            while len(cur) <= last:
                cur.append(None)
            cur[last] = value
    elif isinstance(cur, dict):
        cur[last] = value


def flatten(data: Any, prefix: str = "") -> dict[str, Any]:
    """Flatten dicts but keep lists as leaf values (lists have semantic meaning)."""
    out: dict[str, Any] = {}
    if isinstance(data, dict):
        for key, val in data.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(val, dict) and val:
                out.update(flatten(val, path))
            else:
                out[path] = val
    else:
        out[prefix] = data
    return out


def display_value(value: Any, limit: int = 220) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        parts = [display_value(x, 60) for x in value]
        text = "；".join(parts)
    elif isinstance(value, dict):
        text = ", ".join(f"{k}={display_value(v, 40)}" for k, v in value.items())
    else:
        text = str(value).replace("\n", " ").strip()
    return text[:limit] + ("…" if len(text) > limit else "")