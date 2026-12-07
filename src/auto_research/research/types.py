"""Research type catalogue and dynamic form profiles.

The catalogue is configuration, not evidence.  It never claims that a harness or
an evaluator is available; availability is always read from the discovery /
verification registry at request time.
"""
from __future__ import annotations

from typing import Any

TYPE_ORDER = [
    "algorithm_optimization",
    "prompt_agent_optimization",
    "exploratory_research",
    "paper_reproduction",
    "model_optimization",
    "custom",
]

EVALUATOR_KINDS = [
    "builtin.rule_router",
    "builtin.classification",
    "builtin.evidence_check",
    "command.custom",
    "llm_judge",
    "human",
    "hybrid",
]

EXECUTION_PROFILES = ["cpu_only", "harness_intensive", "gpu_intensive"]
ROUTING_STRATEGIES = ["capability_aware", "round_robin", "manual"]

METRIC_PRESETS: dict[str, list[dict[str, Any]]] = {
    "algorithm_optimization": [
        {
            "name": "macro_f1", "description": "宏平均 F1", "unit": "ratio",
            "range": [0, 1], "direction": "maximize", "role": "primary",
            "weight": 1.0, "minimum_improvement": 0.01,
            "improvement_type": "absolute", "hard_constraint": False,
            "statistical_method": "paired_bootstrap",
        },
        {
            "name": "accuracy", "description": "准确率", "unit": "ratio",
            "range": [0, 1], "direction": "maximize", "role": "secondary",
            "weight": 0.3, "minimum_improvement": 0.0,
            "improvement_type": "absolute", "hard_constraint": False,
            "statistical_method": "paired_bootstrap",
        },
        {
            "name": "latency_ms", "description": "平均单样本推理延迟", "unit": "ms",
            "range": [0, 1000], "direction": "minimize", "role": "secondary",
            "weight": 0.2, "minimum_improvement": 0.0,
            "improvement_type": "absolute", "hard_constraint": True,
            "constraint": {"op": "<=", "value": 5.0},
            "statistical_method": "none",
        },
    ],
    "prompt_agent_optimization": [
        {
            "name": "task_success", "description": "任务成功率（由独立评审协议测量）", "unit": "ratio",
            "range": [0, 1], "direction": "maximize", "role": "primary",
            "weight": 1.0, "minimum_improvement": 0.02,
            "improvement_type": "absolute", "hard_constraint": False,
            "statistical_method": "paired_bootstrap",
        },
        {
            "name": "win_rate", "description": "与基线成对比较的胜率", "unit": "ratio",
            "range": [0, 1], "direction": "maximize", "role": "secondary",
            "weight": 0.5, "minimum_improvement": 0.0,
            "improvement_type": "absolute", "hard_constraint": False,
            "statistical_method": "paired_bootstrap",
        },
        {
            "name": "violation_rate", "description": "违反任务约束的比例", "unit": "ratio",
            "range": [0, 1], "direction": "minimize", "role": "secondary",
            "weight": 0.3, "minimum_improvement": 0.0,
            "improvement_type": "absolute", "hard_constraint": True,
            "constraint": {"op": "<=", "value": 0.05},
            "statistical_method": "none",
        },
    ],
    "exploratory_research": [
        {
            "name": "evidence_strength", "description": "主张-证据可追溯覆盖率（可复现检查）", "unit": "ratio",
            "range": [0, 1], "direction": "maximize", "role": "primary",
            "weight": 1.0, "minimum_improvement": 0.0,
            "improvement_type": "absolute", "hard_constraint": False,
            "statistical_method": "none",
        }
    ],
    "paper_reproduction": [
        {
            "name": "reported_metric", "description": "论文报告的主指标，由复现实验测量", "unit": "ratio",
            "range": [0, 1], "direction": "maximize", "role": "primary",
            "weight": 1.0, "minimum_improvement": 0.0,
            "improvement_type": "absolute", "hard_constraint": False,
            "statistical_method": "paired_bootstrap",
        },
        {
            "name": "reproduction_gap", "description": "与论文报告值的绝对差距", "unit": "ratio",
            "range": [0, 1], "direction": "minimize", "role": "secondary",
            "weight": 0.5, "minimum_improvement": 0.0,
            "improvement_type": "absolute", "hard_constraint": False,
            "statistical_method": "none",
        },
    ],
    "model_optimization": [
        {
            "name": "val_loss", "description": "验证集损失", "unit": "loss",
            "range": [0, 100], "direction": "minimize", "role": "primary",
            "weight": 1.0, "minimum_improvement": 0.005,
            "improvement_type": "relative", "hard_constraint": False,
            "statistical_method": "paired_bootstrap",
        },
        {
            "name": "throughput", "description": "每秒样本吞吐", "unit": "samples/s",
            "range": [0, 100000], "direction": "maximize", "role": "secondary",
            "weight": 0.2, "minimum_improvement": 0.0,
            "improvement_type": "absolute", "hard_constraint": False,
            "statistical_method": "none",
        },
    ],
    "custom": [
        {
            "name": "objective_score", "description": "自定义目标分数（必须由可验证 Evaluator 产生）", "unit": "score",
            "range": [0, 1], "direction": "maximize", "role": "primary",
            "weight": 1.0, "minimum_improvement": 0.01,
            "improvement_type": "absolute", "hard_constraint": False,
            "statistical_method": "paired_bootstrap",
        }
    ],
}

RESEARCH_TYPES: dict[str, dict[str, Any]] = {
    "algorithm_optimization": {
        "label": "算法优化",
        "short": "在固定数据集与评估协议下迭代算法/规则/参数。",
        "description": "适合确定性或可重复的算法改进：固定数据划分、受保护评估器、单变量或多变量搜索。",
        "execution_profile": "cpu_only",
        "default_evaluator": "builtin.rule_router",
        "requires_baseline": True,
        "requires_primary_metric": True,
        "allows_open_ended": False,
        "recommended_harness": "可选：由 Harness 提出更丰富的候选假设。",
        "evaluator_notes": "内置规则路由评估器可直接在本机运行；自定义评估器需要命令白名单与预检验证。",
    },
    "prompt_agent_optimization": {
        "label": "Prompt / Agent 优化",
        "short": "优化提示词、工具调用策略与智能体工作流。",
        "description": "需要可重复的任务套件与独立评审。当前平台不会伪造模型评分；没有已验证 Harness 时会阻塞在预检。",
        "execution_profile": "harness_intensive",
        "default_evaluator": "hybrid",
        "requires_baseline": True,
        "requires_primary_metric": True,
        "allows_open_ended": False,
        "recommended_harness": "必需：至少一个已验证的 MCP 或文件交接 Harness，用于运行候选与独立评审。",
        "evaluator_notes": "hybrid = 自动任务套件 + 人工/LLM 抽查；两者都必须有真实证据。",
    },
    "exploratory_research": {
        "label": "探索性研究",
        "short": "先探索问题空间，再收敛为可验证协议。",
        "description": "允许初始没有明确 Baseline 与主指标；进入正式优化前必须形成可验证协议并冻结。",
        "execution_profile": "harness_intensive",
        "default_evaluator": "builtin.evidence_check",
        "requires_baseline": False,
        "requires_primary_metric": False,
        "allows_open_ended": True,
        "recommended_harness": "建议：使用 Harness 做文献调研与假设生成；证据检查器始终可用。",
        "evaluator_notes": "证据检查器只验证主张是否有可追溯证据，不代表研究结论正确。",
    },
    "paper_reproduction": {
        "label": "论文复现",
        "short": "复现论文方法、指标与关键消融。",
        "description": "以论文报告值为参照，强调环境、数据版本、随机种子与容差记录。",
        "execution_profile": "cpu_only",
        "default_evaluator": "command.custom",
        "requires_baseline": True,
        "requires_primary_metric": True,
        "allows_open_ended": False,
        "recommended_harness": "可选：用于解析论文与生成复现步骤；实验执行仍走受控 Evaluator。",
        "evaluator_notes": "需要提供复现评估命令；论文中的数字只作为参照，不作为本机测量结果。",
    },
    "model_optimization": {
        "label": "模型优化",
        "short": "在 8GB 显存约束内优化模型训练/推理配置。",
        "description": "GPU 任务全局串行，预留 1GiB 显存；预检会拒绝超出可用显存的预算。",
        "execution_profile": "gpu_intensive",
        "default_evaluator": "command.custom",
        "requires_baseline": True,
        "requires_primary_metric": True,
        "allows_open_ended": False,
        "recommended_harness": "可选：Harness 负责代码修改；GPU 执行由本机调度器串行化。",
        "evaluator_notes": "自定义命令必须支持小样本自检模式，预检不会运行完整训练。",
    },
    "custom": {
        "label": "自定义研究",
        "short": "从空白协议开始，完全控制问题、数据与评估。",
        "description": "适合尚未归类的自主研究任务；所有关键字段都可编辑，但必须通过同一套预检。",
        "execution_profile": "cpu_only",
        "default_evaluator": "builtin.classification",
        "requires_baseline": True,
        "requires_primary_metric": True,
        "allows_open_ended": False,
        "recommended_harness": "取决于评估方式：命令评估可 CPU 完成，Prompt/模型研究需要 Harness/GPU。",
        "evaluator_notes": "自定义评估器的输出必须包含声明的全部指标。",
    },
}


def type_profile(research_type: str) -> dict[str, Any]:
    profile = RESEARCH_TYPES.get(research_type)
    if not profile:
        raise KeyError(f"unknown research type: {research_type}")
    return profile


def form_schema(research_type: str) -> dict[str, Any]:
    """Return the dynamic form contract consumed by the wizard."""
    profile = type_profile(research_type)
    return {
        "research_type": research_type,
        "label": profile["label"],
        "execution_profile": profile["execution_profile"],
        "requires_baseline": profile["requires_baseline"],
        "requires_primary_metric": profile["requires_primary_metric"],
        "allows_open_ended": profile["allows_open_ended"],
        "default_evaluator": profile["default_evaluator"],
        "metric_presets": METRIC_PRESETS[research_type],
        "sections": [
            {"key": "definition", "label": "研究定义", "required": True},
            {"key": "hypotheses", "label": "研究假设与路线", "required": not profile["allows_open_ended"]},
            {"key": "dataset", "label": "数据集", "required": True},
            {"key": "baseline", "label": "Baseline", "required": profile["requires_baseline"]},
            {"key": "evaluation", "label": "评估协议", "required": True},
            {"key": "optimization", "label": "优化目标", "required": profile["requires_primary_metric"]},
            {"key": "validation", "label": "验证与留出协议", "required": True},
            {"key": "risks", "label": "风险与不确定性", "required": False},
        ],
        "evaluator_options": EVALUATOR_KINDS,
        "execution_profiles": EXECUTION_PROFILES,
        "routing_strategies": ROUTING_STRATEGIES,
        "notes": profile["evaluator_notes"],
    }


def templates() -> list[dict[str, Any]]:
    out = []
    for key in TYPE_ORDER:
        p = RESEARCH_TYPES[key]
        out.append({
            "key": key,
            "label": p["label"],
            "short": p["short"],
            "description": p["description"],
            "execution_profile": p["execution_profile"],
            "default_evaluator": p["default_evaluator"],
            "requires_baseline": p["requires_baseline"],
            "requires_primary_metric": p["requires_primary_metric"],
            "allows_open_ended": p["allows_open_ended"],
            "recommended_harness": p["recommended_harness"],
        })
    return out