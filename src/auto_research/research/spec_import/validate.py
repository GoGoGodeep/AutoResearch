"""Semantic validation on top of the structural research-protocol schema.

Structural errors that are genuinely resolvable by the preparation stage are
downgraded to `preparation` issues so they do not block saving an import draft.
Everything that affects safety or the meaning of the research stays hard.
"""
from __future__ import annotations

from typing import Any

from ..schema import validate_protocol
from ..types import RESEARCH_TYPES
from .provenance import SCIENTIFIC_GATE_FIELDS


def _issue(
    path: str, code: str, message: str, severity: str = "error",
    *, suggestion: str = "", source: str = "",
) -> dict[str, Any]:
    return {
        "path": path, "code": code, "message": message, "severity": severity,
        "suggestion": suggestion, "source": source,
    }


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def validate_import(
    protocol: dict[str, Any],
    resources: dict[str, Any],
    research_type: str,
    *,
    preparation_paths: set[str] | None = None,
    confirmation_paths: set[str] | None = None,
    provenance: dict[str, dict[str, Any]] | None = None,
    conflicts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    preparation_paths = preparation_paths or set()
    confirmation_paths = confirmation_paths or set()
    provenance = provenance or {}
    conflicts = conflicts or []
    base = validate_protocol(protocol, resources, research_type)
    issues: list[dict[str, Any]] = []

    def source_for(path: str) -> str:
        row = provenance.get(path) or {}
        if not row:
            return ""
        rng = row.get("source_line_range")
        section = row.get("source_section") or ""
        if rng:
            return f"{section or '原文'} L{rng[0]}-{rng[1]}"
        return section

    for err in base.get("errors") or []:
        path = str(err.get("path") or "")
        if path in preparation_paths or any(path.startswith(p + ".") for p in preparation_paths):
            issues.append(_issue(
                path, "preparation_required", err.get("message", ""), "preparation",
                suggestion="在研究准备阶段构建该资源后可消除此问题。",
                source=source_for(path),
            ))
        elif path in confirmation_paths:
            issues.append(_issue(
                path, "needs_confirmation", err.get("message", ""), "warning",
                suggestion="请在审核页面确认或修改该字段。", source=source_for(path),
            ))
        else:
            issues.append(_issue(
                path, str(err.get("code") or "schema"), err.get("message", ""), "error",
                suggestion=_schema_suggestion(path), source=source_for(path),
            ))
    for warn in base.get("warnings") or []:
        issues.append(_issue(
            str(warn.get("path") or ""), str(warn.get("code") or "schema_warning"),
            warn.get("message", ""), "warning", source=source_for(str(warn.get("path") or "")),
        ))

    research = protocol["research"]
    evaluation = research.get("evaluation") or {}
    optimization = research.get("optimization") or {}
    metrics = evaluation.get("metrics") or []
    primary_name = str(optimization.get("primary_metric") or "")
    primary = next((m for m in metrics if m.get("name") == primary_name), None)

    # --- metric scale / threshold consistency ------------------------------
    if primary is None:
        if metrics:
            issues.append(_issue(
                "research.optimization.primary_metric", "primary_unknown",
                "主指标未在指标列表中定义。", "error",
                suggestion="从指标列表中选择一个作为主指标。",
            ))
    else:
        rng = primary.get("range")
        imp = _num(primary.get("minimum_improvement"), 0.0)
        imp_type = str(primary.get("improvement_type") or "absolute")
        if isinstance(rng, list) and len(rng) == 2:
            low, high = _num(rng[0]), _num(rng[1])
            width = high - low
            source_text = ""
            row = provenance.get("research.evaluation.metric_range") or {}
            source_text = str(row.get("source_text") or "")
            says_100 = bool(__import__("re").search(r"0\s*[~～\-—至]\s*100|百分制|0\s*到\s*100", source_text))
            if says_100 and high <= 1:
                issues.append(_issue(
                    "research.evaluation.metric_range", "metric_scale_mismatch",
                    "原文主指标量纲为 0-100，但协议被转换为 0-1；这会改变最小改进阈值的含义。",
                    "error", suggestion="保留 0-100 量纲，最小改进阈值使用绝对分值。",
                    source=source_for("research.evaluation.metric_range"),
                ))
            if imp <= 0:
                issues.append(_issue(
                    "research.evaluation.minimum_improvement", "threshold_positive",
                    "最小改进阈值必须大于 0。", "error",
                    suggestion="给出可检测的绝对或相对改进阈值。",
                    source=source_for("research.evaluation.minimum_improvement"),
                ))
            elif imp_type == "absolute" and imp > width:
                issues.append(_issue(
                    "research.evaluation.minimum_improvement", "threshold_out_of_range",
                    f"最小改进阈值 {imp} 超出主指标值域宽度 {width}。", "error",
                    suggestion="检查阈值单位与指标量纲。",
                ))
            elif high <= 1 and imp >= 1:
                issues.append(_issue(
                    "research.evaluation.minimum_improvement", "threshold_unit_suspect",
                    f"主指标值域为 {rng}，但阈值为 {imp}，疑似把 0-100 的阈值用在了 0-1 量纲上。",
                    "error", suggestion="统一量纲后再设置阈值。",
                ))
        if str(primary.get("direction")) != str(optimization.get("direction")):
            issues.append(_issue(
                "research.optimization.direction", "direction_mismatch",
                "优化方向与主指标方向不一致。", "error",
                suggestion="将优化方向设置为主指标的 maximize/minimize。",
            ))

    # --- weighted composite weights ----------------------------------------
    if str(evaluation.get("mode")) == "weighted":
        total = sum(_num(m.get("weight")) for m in metrics)
        if abs(total - 1.0) > 0.02:
            issues.append(_issue(
                "research.evaluation.metrics", "weight_sum",
                f"加权评估权重之和为 {total:.3f}，应为 1.0。", "warning",
                suggestion="按比例归一化权重，或改用 single 模式。",
                source=source_for("research.evaluation.metrics"),
            ))
    elif str(evaluation.get("mode")) == "single" and len(metrics) > 1:
        components = [m for m in metrics if m is not primary]
        if components and all(_num(m.get("weight")) > 0 for m in components):
            total = sum(_num(m.get("weight")) for m in components)
            if abs(total - 1.0) > 0.05 and abs(total) > 0:
                issues.append(_issue(
                    "research.evaluation.metric_weights", "component_weight_sum",
                    f"主指标的分项权重之和为 {total:.3f}；如作为复合分项，应等于 1.0。",
                    "warning", suggestion="确认分项权重之和是否为 100%。",
                    source=source_for("research.evaluation.metric_weights"),
                ))

    # --- dataset split consistency -----------------------------------------
    dataset = research.get("dataset") or {}
    split = dataset.get("split") if isinstance(dataset.get("split"), dict) else {}
    size = dataset.get("size")
    if split and size:
        total = sum(int(v) for v in split.values() if isinstance(v, (int, float)))
        if total != int(size):
            issues.append(_issue(
                "research.dataset.split", "split_size_mismatch",
                f"数据集规模 {size} 与划分合计 {total} 不一致。", "warning",
                suggestion="确认数据集规模与 dev/validation/holdout 的划分口径。",
                source=source_for("research.dataset.split"),
            ))
    if dataset.get("kind") == "public" and not str(dataset.get("license") or "").strip():
        issues.append(_issue(
            "research.dataset.license", "license_missing",
            "公开数据集未记录使用许可。", "warning",
            suggestion="补充许可证与使用范围。",
            source=source_for("research.dataset.license"),
        ))

    # --- GPU / execution policy --------------------------------------------
    gpu = int(resources.get("gpu_budget_mib") or 0)
    gpu_concurrency = resources.get("gpu_concurrency")
    if gpu == 0 and resources.get("execution_profile") == "gpu_intensive":
        issues.append(_issue(
            "resources.execution_profile", "gpu_profile_without_budget",
            "执行模式为 GPU 密集型，但 GPU 预算为 0。", "error",
            suggestion="要么给出 GPU 预算，要么改为 cpu_only。",
        ))
    if gpu == 0 and gpu_concurrency not in (0, None):
        issues.append(_issue(
            "resources.gpu_concurrency", "gpu_concurrency_without_gpu",
            "GPU 预算为 0，但 GPU 并发不为 0。", "error",
            suggestion="将 GPU 并发设为 0。",
        ))
    if resources.get("execution_profile") == "gpu_intensive" and gpu > 0 and int(resources.get("max_concurrency") or 1) != 1:
        issues.append(_issue(
            "resources.max_concurrency", "gpu_serial",
            "单 GPU 环境下 GPU 任务必须串行。", "error",
            suggestion="将最大并发设为 1。",
        ))
    if resources.get("execution_profile") == "harness_intensive":
        enabled = [h for h in resources.get("harnesses") or [] if isinstance(h, dict) and h.get("enabled")]
        if not enabled:
            issues.append(_issue(
                "resources.harnesses", "harness_required",
                "Harness 密集型研究至少需要一个已启用的 Harness。", "warning",
                suggestion="启用一个已验证的 Harness，或改用 CPU 执行模式。",
            ))

    # --- budget sanity ------------------------------------------------------
    prep = resources.get("preparation_budget") or {}
    prep_minutes = _num(prep.get("wall_time_minutes"), 0)
    if prep_minutes <= 0:
        issues.append(_issue(
            "resources.preparation_budget", "prep_budget",
            "准备时间预算为 0，无法完成数据/基线/评估器准备。", "warning",
            suggestion="给出合理的准备时间（分钟）。",
        ))
    total_hours = resources.get("total_time_budget")
    if total_hours:
        if _num(resources.get("wall_time_hours")) + prep_minutes / 60 > _num(total_hours):
            issues.append(_issue(
                "resources.total_time_budget", "total_budget_exceeded",
                "准备时间 + 正式研究时间超过总时间预算。", "warning",
                suggestion="提高总时间预算或缩减准备/研究时间。",
            ))
    if int(resources.get("experiment_budget") or 0) <= 0:
        issues.append(_issue(
            "resources.experiment_budget", "budget_zero",
            "实验预算必须大于 0。", "error",
            suggestion="至少允许 1 次正式实验。",
        ))

    # --- stop conditions ----------------------------------------------------
    stop = research.get("stop_conditions") or {}
    target = _num(stop.get("target_improvement"), -1)
    minimum = _num(optimization.get("minimum_improvement"), 0)
    if target >= 0 and target <= minimum:
        issues.append(_issue(
            "research.stop_conditions.target_improvement", "target_not_above_threshold",
            f"目标提升 {target} 未高于最小改进阈值 {minimum}；研究目标与接受阈值混淆。",
            "warning", suggestion="目标提升应大于候选接受阈值。",
        ))
    if value_missing := not (research.get("hypotheses") and research.get("routes")):
        issues.append(_issue(
            "research.hypotheses", "research_design_incomplete",
            "研究假设或研究路线缺失。", "warning",
            suggestion="补充可证伪假设与至少一条研究路线。",
        ))

    # --- deliverables / traceability ---------------------------------------
    deliverables = protocol["definition"].get("deliverables") or []
    if deliverables and not research.get("routes"):
        issues.append(_issue(
            "definition.deliverables", "deliverables_untraceable",
            "交付物无法追踪到研究路线。", "warning",
            suggestion="为交付物关联研究路线或说明产出方式。",
        ))

    # --- scientific fields ---------------------------------------------------
    # A template default is not evidence.  These fields change the meaning of
    # the research, so a default/missing value (or an unreviewed low-confidence
    # Agent value) must block confirmation and freeze.
    for path in sorted(SCIENTIFIC_GATE_FIELDS):
        row = provenance.get(path)
        if not row:
            continue
        source_type = str(row.get("source_type") or "")
        if source_type in {"DEFAULT", "MISSING"}:
            issues.append(_issue(
                path, "scientific_default",
                "科学字段仍是系统默认值或缺失，必须由文档/Agent 提供并核对原文。",
                "error",
                suggestion="在审核页编辑或接受一个有原文依据的值；不得用默认值冒充文档内容。",
                source=source_for(path),
            ))
        elif source_type == "INFERRED" and (
            row.get("review_required") or str(row.get("confidence_level") or "") == "low"
        ):
            issues.append(_issue(
                path, "scientific_review_required",
                "科学字段来自 Agent 推断，但未通过来源定位或置信度过低，需要用户确认。",
                "error",
                suggestion="检查 Agent 给出的原文引用，确认或修改该字段。",
                source=source_for(path),
            ))
        elif source_type == "INFERRED":
            issues.append(_issue(
                path, "scientific_agent_filled",
                "科学字段由 Agent 从原文引用中提取，已通过来源定位。",
                "warning",
                suggestion="可在审核页核对引用后接受。",
                source=source_for(path),
            ))

    # --- conflicts ----------------------------------------------------------
    for conflict in conflicts:
        severity = "error" if (conflict.get("protected") or conflict.get("scientific")) else "warning"
        issues.append(_issue(
            conflict["path"], "field_conflict",
            f"字段存在多个来源不一致的定义（{len(conflict.get('values') or [])} 个候选），需用户确认。",
            severity, suggestion="在审核页选择保留哪个值。",
            source=source_for(conflict["path"]),
        ))

    errors = [x for x in issues if x["severity"] == "error"]
    warnings = [x for x in issues if x["severity"] == "warning"]
    preparation = [x for x in issues if x["severity"] == "preparation"]
    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "preparation": preparation,
        "issues": issues,
        "summary": {
            "errors": len(errors),
            "warnings": len(warnings),
            "preparation": len(preparation),
            "metrics": len(metrics),
            "primary_metric": primary_name,
            "gpu_budget_mib": gpu,
            "experiment_budget": int(resources.get("experiment_budget") or 0),
            "research_type": research_type,
            "research_type_label": RESEARCH_TYPES.get(research_type, {}).get("label", research_type),
        },
    }


def _schema_suggestion(path: str) -> str:
    if "dataset" in path:
        return "在数据集章节补充名称、类型、路径/生成器与划分。"
    if "baseline" in path:
        return "在 Baseline 章节说明参考实现、类型与可执行入口。"
    if "evaluator" in path:
        return "说明评估器类型；自定义评估器需给出受保护的可执行入口。"
    if "metric" in path or "optimization" in path:
        return "给出指标名、值域、方向、权重与最小改进阈值。"
    if "resources" in path:
        return "检查资源预算的数值、单位与系统上限。"
    return "请在审核页面修正该字段。"