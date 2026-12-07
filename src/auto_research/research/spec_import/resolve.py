"""Missing-field resolution and preparation-task planning.

A missing field never blocks the import draft.  It is classified as optional,
inferable, preparation-required or user-confirmation-required, and the review
page shows only the items the user actually has to act on.
"""
from __future__ import annotations

from typing import Any

from .provenance import FIELD_BY_PATH, FIELD_REGISTRY, get_path, get_registry_value

# Fields that are safe to leave at a clearly labelled default.
_OPTIONAL_DEFAULTS = {
    "definition.workspace", "definition.description", "definition.scope",
    "research.dataset.split_strategy", "research.dataset.version", "research.dataset.random_seed",
    "research.dataset.notes", "research.dataset.license", "research.dataset.sha256",
    "research.evaluation.mode", "research.evaluation.aggregation_method",
    "research.evaluation.evaluation_protection", "research.evaluation.holdout_protection",
    "research.evaluation.statistical_validation", "resources.routing_strategy",
    "resources.max_concurrency", "resources.cpu_budget_cores", "resources.memory_budget_gb",
    "resources.task_budget", "resources.max_retries", "resources.agent_task_timeout",
    "definition.artifacts", "research.assumptions", "research.uncertainties",
}

_CONFIRM_PATHS = {
    "research.evaluation.primary_metric": "主指标直接决定研究方向，必须由用户确认。",
    "research.evaluation.metric_weights": "指标权重会影响综合评分，必须由用户确认。",
    "research.evaluation.hard_constraints": "硬约束会影响候选是否可接受。",
    "research.dataset.license": "数据使用许可不明确，需确认是否有权使用。",
    "resources.token_budget": "原文未给出 Token 预算；不得由系统虚构。",
    "resources.preparation_budget": "准备时间预算来自建议值，需要用户确认。",
    "resources.per_experiment_timeout_s": "单次候选实验超时来自建议值，需要用户确认。",
    "resources.total_time_budget": "原文未给出总时间预算。",
    "resources.gpu_budget_mib": "GPU 使用策略需要用户确认。",
    "research.evaluation.evaluator.kind": "评估协议尚不明确，需要用户确认评估器。",
}


def value_missing(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _needs_build(*texts: Any) -> bool:
    joined = " ".join(str(x or "") for x in texts).lower()
    return any(k in joined for k in (
        "待实现", "尚未实现", "未实现", "需要实现", "待构建", "尚未构建",
        "尚不存在", "需在研究准备阶段", "必须在研究准备阶段", "需要研究准备阶段",
        "to be implemented", "not implemented", "not yet implemented", "must be generated",
    ))


def _field(path: str):
    return FIELD_BY_PATH.get(path)


def _prep_task(
    kind: str, title: str, detail: str, source_field: str, acceptance: str, evidence: str = "",
) -> dict[str, Any]:
    return {
        "kind": kind,
        "title": title,
        "detail": detail,
        "status": "pending",
        "source_field": source_field,
        "acceptance": acceptance,
        "evidence": evidence[:600],
        "generated_by": "import_missing_field_resolver",
    }


def resolve_missing(
    protocol: dict[str, Any],
    resources: dict[str, Any],
    *,
    research_type: str,
    semantic_status: dict[str, Any] | None = None,
    security: dict[str, Any] | None = None,
    allow_external_transfer: bool = False,
    provenance: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    provenance = provenance or {}

    def prov_text(path: str) -> str:
        row = provenance.get(path) or {}
        return " ".join(str(row.get(k) or "") for k in ("source_text", "notes"))

    preparation_tasks: list[dict[str, Any]] = []
    review_items: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    suggestions: list[dict[str, Any]] = []

    dataset = protocol["research"].get("dataset") or {}
    baseline = protocol["research"].get("baseline") or {}
    evaluation = protocol["research"].get("evaluation") or {}
    evaluator = evaluation.get("evaluator") or {}
    optimization = protocol["research"].get("optimization") or {}
    metrics = evaluation.get("metrics") or []
    primary_name = str(optimization.get("primary_metric") or "")
    primary = next((m for m in metrics if m.get("name") == primary_name), None)
    preparation_paths: set[str] = set()
    confirmation_paths: set[str] = {
        "research.hypotheses",
        "research.baseline.self_test_command",
        "research.evaluation.evaluator.allow_command_execution",
    }

    # --- preparation-required resources -------------------------------------
    if dataset.get("kind") == "synthetic" and (
        not str(dataset.get("generator") or "").strip()
        or _needs_build(prov_text("research.dataset.generator"), dataset.get("notes"))
    ):
        preparation_paths.add("research.dataset.generator")
        preparation_tasks.append(_prep_task(
            "dataset",
            "实现并运行数据集生成器",
            f"数据集「{dataset.get('name') or '未命名'}」声明为合成数据，但未提供可执行生成器。"
            "研究准备阶段必须生成数据、记录 SHA-256 与划分，不能用占位数据冒充。",
            "research.dataset.generator",
            "生成器可重复运行；产出数据条数与协议一致；记录 SHA-256、随机种子与划分。",
        ))
    if dataset.get("kind") in {"local", "public"} and not str(dataset.get("path") or "").strip():
        preparation_paths.add("research.dataset.path")
        preparation_tasks.append(_prep_task(
            "dataset", "准备数据集文件",
            "协议声明使用本地/公开数据集，但未提供已下载的数据路径。导入不会自动下载数据。",
            "research.dataset.path",
            "数据位于允许的工作区路径；记录许可、版本与 SHA-256。",
        ))
    if dataset.get("kind") == "synthetic" and dataset.get("split"):
        split = dataset.get("split") or {}
        size = dataset.get("size")
        total = sum(int(v) for v in split.values() if isinstance(v, (int, float)))
        if size and total and int(size) != total:
            review_items.append({
                "kind": "risk", "severity": "medium", "path": "research.dataset.split",
                "label": "数据划分",
                "message": f"数据集规模 {size} 与 dev+validation+holdout={total} 不一致，需要确认以哪个为准。",
                "evidence": f"size={size}, split={split}",
            })

    if str(baseline.get("kind") or "") in {"script", "command", "repo"}:
        if not str(baseline.get("command") or baseline.get("path") or "").strip() or _needs_build(
            prov_text("research.baseline.command"), prov_text("research.baseline.kind"), baseline.get("description")
        ):
            preparation_paths.add("research.baseline.command")
            preparation_tasks.append(_prep_task(
                "baseline", "实现可执行的 Baseline",
                f"Baseline「{baseline.get('name') or '未命名'}」尚未提供可执行入口。"
                "准备阶段必须实现、自检并记录真实测量值。",
                "research.baseline.command",
                "Baseline 自检命令成功；在 dev 划分上产出真实指标；记录 commit/版本。",
                evidence=str(baseline.get("description") or ""),
            ))
        elif not str(baseline.get("self_test_command") or "").strip():
            review_items.append({
                "kind": "confirm", "severity": "medium", "path": "research.baseline.self_test_command",
                "label": "Baseline 自检命令",
                "message": "自定义 Baseline 缺少 self_test_command；预检不会执行未声明契约的命令。",
                "evidence": str(baseline.get("command") or ""),
            })

    if str(evaluator.get("kind") or "") == "command.custom":
        if not str(evaluator.get("command") or evaluator.get("path") or "").strip() or _needs_build(
            prov_text("research.evaluation.evaluator.command"),
            prov_text("research.evaluation.evaluator.path"),
            evaluator.get("notes"),
        ):
            preparation_paths.add("research.evaluation.evaluator.command")
            preparation_tasks.append(_prep_task(
                "evaluator", "实现独立确定性 Evaluator",
                "协议要求独立评估器，但尚未提供实现。准备阶段必须编写受保护评估器，并通过小样本自检。",
                "research.evaluation.evaluator.command",
                "评估器只能读取候选提交的预测/产物；输出声明的主指标与全部辅指标；不得读取留出标签。",
                evidence=str(evaluator.get("notes") or ""),
            ))
    if str(evaluator.get("kind") or "") in {"llm_judge", "human", "hybrid"}:
        review_items.append({
            "kind": "confirm", "severity": "high", "path": "research.evaluation.evaluator.kind",
            "label": "外部评审通道",
            "message": "该评估器依赖 LLM/人工评审，目前尚未完成能力验证；协议可保存，但预检会阻塞正式运行。",
            "evidence": str(evaluator.get("kind")),
        })

    if resources.get("execution_profile") == "harness_intensive":
        enabled = [h for h in resources.get("harnesses") or [] if h.get("enabled")]
        if not enabled:
            review_items.append({
                "kind": "confirm", "severity": "high", "path": "resources.harnesses",
                "label": "Harness",
                "message": "Harness 密集型研究需要至少一个已验证 Harness；当前协议未启用任何 Harness。",
                "evidence": "",
            })

    # --- explicit missing required fields -----------------------------------
    required_paths = [
        ("definition.question", "研究问题"),
        ("definition.objectives", "研究目标"),
        ("research.hypotheses", "研究假设"),
        ("research.routes", "研究路线"),
        ("research.dataset.name", "数据集名称"),
        ("research.evaluation.metrics", "评估指标"),
        ("resources.stop_conditions", "停止条件"),
        ("definition.deliverables", "预期交付物"),
    ]
    for path, label in required_paths:
        value = get_registry_value(protocol, resources, path)
        if value_missing(value) and path not in preparation_paths:
            classification = "user_confirmation_required" if path in _CONFIRM_PATHS else "missing"
            missing.append({
                "path": path, "label": label, "classification": classification,
                "reason": "原文未提供该字段，系统不会虚构。",
                "suggestion": _suggestion_for(path, protocol, research_type),
            })

    # --- registry-wide missing classification --------------------------------
    for spec in FIELD_REGISTRY:
        value = get_registry_value(protocol, resources, spec.path)
        if not value_missing(value):
            continue
        if any(m["path"] == spec.path for m in missing):
            continue
        if spec.path in preparation_paths:
            classification = "preparation_required"
            reason = "需要研究准备阶段构建该资源。"
        elif spec.path == "research.dataset.license" and str(dataset.get("kind") or "") != "public":
            classification = "optional"
            reason = "非公开数据集不强制记录公开许可。"
        elif spec.path in _CONFIRM_PATHS or spec.path in confirmation_paths:
            classification = "user_confirmation_required"
            reason = _CONFIRM_PATHS.get(spec.path, "该字段影响研究执行，需用户确认。")
        elif spec.optional or spec.path in _OPTIONAL_DEFAULTS:
            classification = "optional"
            reason = "可选字段；可使用明确标注的默认值，不影响研究执行。"
        elif spec.defaultable:
            classification = "optional"
            reason = "系统默认值可用；已标注为 DEFAULT。"
        else:
            classification = "missing"
            reason = "原文未提供该字段，系统不会虚构。"
        missing.append({
            "path": spec.path, "label": spec.label, "classification": classification,
            "reason": reason, "suggestion": _suggestion_for(spec.path, protocol, research_type),
        })

    # --- inferable suggestions (deterministic, clearly labelled) ------------
    if value_missing(protocol["definition"].get("description")) and protocol["definition"].get("background"):
        suggestions.append({
            "path": "definition.description", "value": protocol["definition"]["background"],
            "reason": "可由研究背景确定性推导为研究描述。", "source_type": "DERIVED",
        })
    if value_missing(protocol["research"].get("input_definition")):
        suggestions.append({
            "path": "research.input_definition",
            "value": f"与「{protocol['definition'].get('question') or '研究问题'}」相关的输入数据/候选产物，由数据契约定义。",
            "reason": "根据研究问题推导的输入定义草案，需审核。", "source_type": "INFERRED",
        })
    if value_missing(protocol["research"].get("output_definition")):
        suggestions.append({
            "path": "research.output_definition",
            "value": "可复现的最优候选、指标报告与实验记录。",
            "reason": "根据交付物推导的输出定义草案，需审核。", "source_type": "INFERRED",
        })
    if value_missing(protocol["research"].get("decision_protocol")) and optimization.get("primary_metric"):
        suggestions.append({
            "path": "research.decision_protocol",
            "value": f"当 {optimization.get('primary_metric')} 在冻结评估协议下超过最小改进阈值且满足硬约束时接受候选。",
            "reason": "由优化目标推导的决策协议草案。", "source_type": "DERIVED",
        })

    # --- user confirmation items -------------------------------------------
    for path, message in _CONFIRM_PATHS.items():
        if path == "research.dataset.license":
            if str(dataset.get("kind") or "") != "public":
                continue
            value = get_path(protocol, path)
            if not value_missing(value):
                continue
        if path == "research.evaluation.primary_metric" and primary is None:
            review_items.append({
                "kind": "confirm", "severity": "high", "path": path, "label": "主指标",
                "message": "文档中的主指标不唯一或不明确，需要用户确认。", "evidence": "",
            })
        elif path in {"resources.token_budget", "resources.total_time_budget"}:
            if value_missing(get_path(resources, path.split(".", 1)[1])):
                review_items.append({
                    "kind": "confirm", "severity": "low", "path": path,
                    "label": _field(path).label if _field(path) else path,
                    "message": message, "evidence": "原文未提供；不得虚构。",
                })
        elif path == "resources.preparation_budget":
            prep = resources.get("preparation_budget") or {}
            if prep.get("wall_time_minutes"):
                review_items.append({
                    "kind": "confirm", "severity": "medium", "path": path,
                    "label": "准备时间预算",
                    "message": "准备时间来自原文建议值，需确认是否作为上限。",
                    "evidence": f"{prep.get('wall_time_minutes')} 分钟",
                })
        elif path in _CONFIRM_PATHS and value_missing(
            get_path(protocol, path) if not path.startswith("resources.") else get_path(resources, path.split(".", 1)[1])
        ):
            review_items.append({
                "kind": "confirm", "severity": "medium", "path": path,
                "label": _field(path).label if _field(path) else path,
                "message": message, "evidence": "",
            })

    if primary and str(primary.get("improvement_type")) == "absolute" and isinstance(primary.get("range"), list) and len(primary["range"]) == 2:
        low, high = primary["range"]
        if high <= 1 and float(primary.get("minimum_improvement") or 0) >= 1:
            review_items.append({
                "kind": "risk", "severity": "high", "path": "research.evaluation.minimum_improvement",
                "label": "最小改进阈值",
                "message": f"主指标量纲为 {primary['range']}，但最小改进阈值为 {primary.get('minimum_improvement')}，疑似量纲错误。",
                "evidence": f"range={primary['range']}",
            })

    if semantic_status and semantic_status.get("status") in {"blocked", "invalid", "failed"}:
        review_items.append({
            "kind": "confirm", "severity": "medium", "path": "semantic",
            "label": "Harness 语义解析",
            "message": semantic_status.get("reason") or "Harness 语义解析未完成；确定性字段已保留。",
            "evidence": semantic_status.get("blocked_code") or semantic_status.get("status"),
        })
    elif semantic_status and semantic_status.get("status") == "queued":
        review_items.append({
            "kind": "confirm", "severity": "low", "path": "semantic",
            "label": "Harness 语义解析",
            "message": "语义解析任务已入队；完成后可刷新结果。",
            "evidence": semantic_status.get("task_id"),
        })

    if security and security.get("high"):
        review_items.append({
            "kind": "risk", "severity": "high", "path": "security",
            "label": "导入安全",
            "message": f"文档包含 {security['high']} 个高风险项；已按不可信输入处理，未执行任何内容。",
            "evidence": security.get("summary"),
        })

    if not allow_external_transfer:
        review_items.append({
            "kind": "confirm", "severity": "low", "path": "external_transfer",
            "label": "外部数据传输",
            "message": "未授权把研究文档发送给桌面 Harness；确定性解析不受影响。",
            "evidence": "allow_external_transfer=false",
        })

    return {
        "missing": missing,
        "preparation_tasks": [
            {"id": f"prep_{i + 1}", **task} for i, task in enumerate(preparation_tasks)
        ],
        "preparation_paths": sorted(preparation_paths),
        "confirmation_paths": sorted(confirmation_paths),
        "review_items": review_items,
        "suggestions": suggestions,
        "counts": {
            "missing": sum(1 for m in missing if m["classification"] == "missing"),
            "optional": sum(1 for m in missing if m["classification"] == "optional"),
            "inferable": sum(1 for m in missing if m["classification"] == "inferable"),
            "preparation_required": sum(1 for m in missing if m["classification"] == "preparation_required"),
            "user_confirmation_required": sum(1 for m in missing if m["classification"] == "user_confirmation_required"),
        },
    }


def _suggestion_for(path: str, protocol: dict[str, Any], research_type: str) -> str:
    if path == "definition.question":
        objective = (protocol["definition"].get("objectives") or [""])[0]
        return f"可将第一个研究目标改写为可检验问题：{objective[:120]}" if objective else "请补充一个可被数据与评估协议检验的研究问题。"
    if path == "research.hypotheses":
        return "将候选路线改写为『若……则……，否则被证伪』形式的假设。"
    if path == "research.routes":
        return "至少给出一个受控变异路线与一个基线对照路线。"
    if path == "research.evaluation.metrics":
        return "给出可测量的主指标、值域、方向与最小改进阈值。"
    if path == "definition.deliverables":
        return "列出源代码、研究报告、实验记录、复现文档等可追踪交付物。"
    if path == "research.dataset.name":
        return "说明数据集名称、来源、规模与划分。"
    return "请在审核页面补充；系统不会用默认值掩盖未知。"