"""AI Research Planner.

Two execution paths:

* ``harness`` — a real task is created through the existing Harness Broker
  (``bridge.service``) and the plan is accepted only after a real worker result
  passes schema validation.
* ``deterministic`` — a local, rule-based plan derived from the research type
  template and the user's definition.  It is labelled as such, never presents
  itself as model output, and never invents literature or measurements.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .. import db
from ..bridge.service import BridgeError, create_task
from ..config import new_id, now_iso
from ..harness.discovery import PRODUCTS
from ..harness.verification import apply_verification
from .schema import (
    default_protocol,
    default_resources,
    merge_plan_into_protocol,
    normalize_protocol,
    normalize_resources,
)
from .types import METRIC_PRESETS, RESEARCH_TYPES, type_profile


class PlanFeasibility(BaseModel):
    status: Literal["feasible", "feasible_with_risks", "not_feasible", "unknown"] = "unknown"
    reasons: list[str] = Field(default_factory=list)


class PlanRoute(BaseModel):
    name: str
    description: str = ""
    risk: str = ""


class PlanDataset(BaseModel):
    name: str
    kind: str = "synthetic"
    path: str = ""
    sha256: str = ""
    license: str = ""
    split: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""


class PlanBaseline(BaseModel):
    name: str = ""
    kind: str = "builtin"
    ref: str = ""
    command: str = ""
    description: str = ""
    expected: dict[str, Any] = Field(default_factory=dict)


class PlanMetric(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: str
    description: str = ""
    unit: str = ""
    range: list[float] = Field(default_factory=lambda: [0.0, 1.0])
    direction: Literal["maximize", "minimize"] = "maximize"
    role: Literal["primary", "secondary"] = "secondary"
    weight: float = 1.0
    minimum_improvement: float = 0.0
    improvement_type: Literal["absolute", "relative"] = "absolute"
    hard_constraint: bool = False
    statistical_method: str = "none"
    constraint: dict[str, Any] | None = None


class PlanEvaluator(BaseModel):
    kind: str = "builtin.classification"
    profile: str = "research_evaluator_v1"
    command: str = ""
    evaluate_py: str = ""
    allow_command_execution: bool = False
    protected: bool = True
    judge: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""


class PlanValidation(BaseModel):
    method: str = "paired_bootstrap"
    rounds: int = 160
    confidence: float = 0.9
    seeds: list[int] = Field(default_factory=lambda: [11, 29, 47])


class PlanHoldout(BaseModel):
    enabled: bool = True
    once: bool = True
    split: str = "holdout"
    custodian: str = "trusted_finalizer"


class PlanConstraint(BaseModel):
    name: str = ""
    metric: str = ""
    op: str = "<="
    value: float = 0.0


class PlanEvaluation(BaseModel):
    evaluator: PlanEvaluator = Field(default_factory=PlanEvaluator)
    mode: Literal["single", "weighted", "pareto"] = "single"
    metrics: list[PlanMetric] = Field(default_factory=list)
    validation: PlanValidation = Field(default_factory=PlanValidation)
    holdout: PlanHoldout = Field(default_factory=PlanHoldout)
    constraints: list[PlanConstraint] = Field(default_factory=list)


class PlanOptimization(BaseModel):
    primary_metric: str = ""
    direction: Literal["maximize", "minimize"] = "maximize"
    minimum_improvement: float = 0.01
    improvement_type: Literal["absolute", "relative"] = "absolute"


class PlanStrategy(BaseModel):
    name: str = "coordinate_search"
    exploration_ratio: float = 0.3
    max_candidates: int = 14
    notes: str = ""


class PlanHypothesis(BaseModel):
    statement: str
    rationale: str = ""
    falsification: str = ""


class PlanRisk(BaseModel):
    risk: str
    impact: str = ""
    mitigation: str = ""


class PlanReference(BaseModel):
    title: str
    url: str
    note: str = ""


class PlanDefinition(BaseModel):
    background: str = ""
    question: str = ""
    objectives: list[str] = Field(default_factory=list)
    deliverables: list[str] = Field(default_factory=list)


class PlanResources(BaseModel):
    execution_profile: str = "cpu_only"
    routing_strategy: str = "capability_aware"
    max_concurrency: int = 1
    token_budget: int | None = None
    task_budget: int = 40
    experiment_budget: int = 12
    preparation_budget: dict[str, int] = Field(default_factory=dict)
    wall_time_hours: float = 2.0
    cpu_budget_cores: int = 4
    gpu_budget_mib: int = 0
    memory_budget_gb: int = 8
    per_experiment_timeout_s: int = 120
    max_retries: int = 2
    no_progress_threshold: int = 4
    stop_conditions: list[str] = Field(default_factory=list)


class PlannerPlan(BaseModel):
    model_config = ConfigDict(extra="allow")
    understanding: str = ""
    task_type: str = ""
    feasibility: PlanFeasibility = Field(default_factory=PlanFeasibility)
    gaps: list[str] = Field(default_factory=list)
    routes: list[PlanRoute] = Field(default_factory=list)
    dataset: PlanDataset | None = None
    baseline: PlanBaseline | None = None
    evaluation: PlanEvaluation | None = None
    optimization: PlanOptimization | None = None
    strategy: PlanStrategy | None = None
    hypotheses: list[PlanHypothesis] = Field(default_factory=list)
    resources: PlanResources | None = None
    risks: list[PlanRisk] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    literature: list[PlanReference] = Field(default_factory=list)
    definition: PlanDefinition | None = None


PLANNER_PROMPT = """你是 Auto Research Lab 的 Research Planner。你的输出是一个结构化的研究协议草案，不是实验结果。

## 硬性规则
- 不得伪造文献、实验数据、指标数值、Harness 能力或数据许可。文献列表只能包含你确实知道的真实论文，并给出可核验 URL；不确定就留空。
- 不得假设当前环境有未验证的能力。只能使用上下文中列出的 Harness 能力状态；未验证的能力必须写入 gaps/uncertainties。
- 评测指标必须可测量、有方向、有值域；需要外部评审（LLM judge/human）时必须明确写为未验证的外部通道。
- 正式研究必须可证伪：每个假设都要有 falsification 标准。
- 只输出一个 JSON 对象，不要 Markdown 代码围栏，不要额外说明。

## JSON Schema（字段可多余，但以下字段必须存在）
{
  "understanding": "对需求的理解",
  "task_type": "algorithm_optimization | prompt_agent_optimization | exploratory_research | paper_reproduction | model_optimization | custom",
  "feasibility": {"status": "feasible | feasible_with_risks | not_feasible | unknown", "reasons": ["..."]},
  "gaps": ["尚未明确的问题"],
  "routes": [{"name": "...", "description": "...", "risk": "..."}],
  "dataset": {"name": "...", "kind": "synthetic | local | public | builtin", "path": "", "sha256": "", "license": "", "split": {"dev": 0, "holdout": 0}, "notes": "..."},
  "baseline": {"name": "...", "kind": "builtin | script | command | repo | none", "ref": "", "command": "", "description": ""},
  "evaluation": {
    "evaluator": {"kind": "builtin.rule_router | builtin.classification | builtin.evidence_check | command.custom | llm_judge | human | hybrid", "protected": true, "allow_command_execution": false},
    "mode": "single | weighted | pareto",
    "metrics": [{"name": "macro_f1", "description": "...", "unit": "ratio", "range": [0,1], "direction": "maximize", "role": "primary", "weight": 1.0, "minimum_improvement": 0.01, "improvement_type": "absolute", "hard_constraint": false, "statistical_method": "paired_bootstrap"}],
    "validation": {"method": "paired_bootstrap", "rounds": 160, "confidence": 0.9, "seeds": [11,29,47]},
    "holdout": {"enabled": true, "once": true, "split": "holdout", "custodian": "trusted_finalizer"},
    "constraints": []
  },
  "optimization": {"primary_metric": "macro_f1", "direction": "maximize", "minimum_improvement": 0.01, "improvement_type": "absolute"},
  "strategy": {"name": "coordinate_search", "exploration_ratio": 0.3, "max_candidates": 14, "notes": ""},
  "hypotheses": [{"statement": "...", "rationale": "...", "falsification": "..."}],
  "resources": {"execution_profile": "cpu_only | harness_intensive | gpu_intensive", "task_budget": 40, "experiment_budget": 12, "wall_time_hours": 2, "gpu_budget_mib": 0, "max_concurrency": 1},
  "risks": [{"risk": "...", "impact": "...", "mitigation": "..."}],
  "assumptions": ["..."],
  "uncertainties": ["..."],
  "literature": []
}
"""


def _provider_caps(provider: str) -> dict[str, Any]:
    row = db.query_one("SELECT capabilities_json FROM harness_workers WHERE provider=?", (provider,))
    caps = db.json_load(row["capabilities_json"], {}) if row else {}
    caps = caps.get("capabilities", caps)
    return apply_verification(provider, caps)


def verified_transports(provider: str) -> list[str]:
    caps = _provider_caps(provider)
    return [m for m in ("mcp_pull", "file_handoff") if (caps.get(m) or {}).get("status") == "verified"]


def choose_provider(requested: str | None = None) -> tuple[str | None, str | None]:
    providers = list(PRODUCTS.keys())
    if requested:
        providers = [requested] if requested in providers else []
    scored: list[tuple[int, str, str]] = []
    for provider in providers:
        transports = verified_transports(provider)
        if "mcp_pull" in transports:
            scored.append((0, provider, "mcp"))
        elif "file_handoff" in transports:
            scored.append((1, provider, "file"))
    if not scored:
        reason = "没有已验证的 Harness 传输通道（MCP 或文件交接）；请先在智能体中心完成一次真实往返自检"
        return None, reason
    scored.sort()
    return scored[0][1], scored[0][2]


def _current_definition(project: dict[str, Any]) -> dict[str, Any]:
    protocol = db.json_load(project.get("protocol_json"), {})
    return (protocol.get("definition") or {}) if isinstance(protocol, dict) else {}


def _context(project: dict[str, Any]) -> dict[str, Any]:
    caps = {}
    for provider in PRODUCTS:
        caps[provider] = {
            "transports": verified_transports(provider),
            "capabilities": {
                k: (v or {}).get("status")
                for k, v in _provider_caps(provider).items()
            },
        }
    gpu = None
    try:
        from .. import resources

        gpu = resources.gpu_sample()
    except Exception:
        gpu = None
    protocol = db.json_load(project.get("protocol_json"), {})
    return {
        "project": {"id": project["id"], "name": project["name"], "research_type": project.get("research_type")},
        "definition": _current_definition(project),
        "existing_protocol": protocol.get("research") or {},
        "harness": caps,
        "gpu": gpu,
        "platform_constraints": [
            "单机 Windows，单 GPU RTX 5060 Ti 8GB，GPU 全局串行，预留 1GiB",
            "无 Docker/WSL；候选代码执行默认禁用",
            "不得读取客户端凭据或绕过 Harness 配额",
        ],
        "output_schema": "research_planner_plan.v1",
    }


def _deterministic_plan(project: dict[str, Any], instructions: str = "") -> dict[str, Any]:
    research_type = project.get("research_type") or "algorithm_optimization"
    profile = type_profile(research_type)
    definition = _current_definition(project)
    protocol = normalize_protocol(db.json_load(project.get("protocol_json"), {}), research_type)
    resources = normalize_resources(db.json_load(project.get("resources_json"), {}), research_type)
    question = str(definition.get("question") or project.get("name") or "待明确的研究问题")
    objectives = [str(x) for x in (definition.get("objectives") or []) if str(x).strip()]
    if not objectives:
        objectives = [f"围绕「{question}」建立可验证的研究协议"]
    metrics = [dict(m) for m in (protocol["research"]["evaluation"].get("metrics") or METRIC_PRESETS[research_type])]
    primary = next((m for m in metrics if m.get("role") == "primary"), metrics[0])
    dataset = dict(protocol["research"].get("dataset") or {})
    if not dataset.get("name"):
        if research_type == "algorithm_optimization":
            dataset.update({
                "name": "synthetic_support_router_v1",
                "kind": "synthetic",
                "notes": "由内置确定性生成器在运行时构造，带 SHA-256 指纹；不是外部真实数据。",
                "split": {"dev": 1200, "holdout": 500},
            })
        else:
            dataset.update({
                "name": "待准备数据集",
                "kind": "synthetic" if not dataset.get("path") else dataset.get("kind", "local"),
                "notes": "数据尚未准备；研究准备阶段必须生成或校验数据并记录 SHA-256。",
            })
    baseline = dict(protocol["research"].get("baseline") or {})
    if research_type == "algorithm_optimization":
        baseline.update({
            "name": baseline.get("name") or "baseline_weighted_rules_v0",
            "kind": "builtin",
            "ref": "rule_router_v0",
            "description": "确定性关键词规则路由器；在固定 dev 划分上测量 macro-F1 与延迟。",
        })
    elif not baseline.get("name"):
        baseline.update({
            "name": "待实现 Baseline",
            "kind": "none" if not profile["requires_baseline"] else baseline.get("kind", "command"),
            "description": "准备阶段必须提供可执行基线并记录真实测量结果。",
        })
    routes_by_type = {
        "algorithm_optimization": [
            ("误差分析驱动的受控变异", "先定位最弱类别与混淆对，再做单变量规则/特征变异，最后做组合验证。", "dev 过拟合、类别不平衡"),
            ("约束折衷搜索", "同时跟踪主指标与延迟/资源硬约束，用 Pareto 前沿筛掉不可部署候选。", "约束冲突导致无可接受方案"),
            ("独立验证与停止规则", "固定评估器与 holdout；按预算、显著性、连续无改进触发停止。", "holdout 只看一次，样本量不足"),
        ],
        "prompt_agent_optimization": [
            ("固定任务套件回归", "先冻结任务集与评分 rubric，再做提示/工作流变体。", "任务集泄漏或评分漂移"),
            ("轨迹诊断", "分析工具调用失败、上下文溢出与约束违反，形成可证伪的改进假设。", "缺少可观测轨迹"),
            ("独立评审与人工抽查", "自动指标 + 盲评抽查；无已验证评审通道时阻塞。", "评审成本与一致性问题"),
        ],
        "exploratory_research": [
            ("证据地图", "先收集可核验资料并建立主张-证据映射。", "资料不可核验或来源冲突"),
            ("小规模可证伪实验", "用最小实验区分竞争性解释。", "探索阶段指标不稳定"),
            ("协议收敛", "把开放问题收敛为可冻结的数据/基线/评估协议。", "过早收敛导致遗漏方向"),
        ],
        "paper_reproduction": [
            ("环境与数据对齐", "对齐论文版本、数据划分、依赖与随机种子。", "论文细节缺失"),
            ("基线复现", "先复现报告基线，再复现主结果。", "硬件差异导致不可比"),
            ("差距分析", "记录与报告值的差距及可能原因，不做选择性报告。", "只报告有利结果"),
        ],
        "model_optimization": [
            ("显存预算与基线", "先测量可用显存与基线吞吐，再规划训练规模。", "8GB 显存不足"),
            ("受控训练变体", "单变量调整数据/优化器/结构，串行执行 GPU 任务。", "训练噪声与随机性"),
            ("效率-质量权衡", "用验证损失与吞吐构建 Pareto 前沿。", "过拟合验证集"),
        ],
        "custom": [
            ("基线优先", "先建立可执行基线，再探索变体。", "评估器不可执行"),
            ("受控变异", "一次改变一个因素，记录全部负结果。", "混杂变量"),
            ("独立验证", "冻结协议后做一次独立验证。", "验证集泄漏"),
        ],
    }
    routes = [
        {"name": n, "description": d, "risk": r}
        for n, d, r in routes_by_type[research_type]
    ]
    hypotheses = [
        {
            "statement": f"针对「{question}」，受控变体能够在冻结评估协议下取得超过最小改进阈值的提升。",
            "rationale": "基于当前目标与可用评估器提出的可检验假设。",
            "falsification": "在冻结协议下，提升低于阈值或统计验证不通过。",
        },
        {
            "statement": f"在保持硬约束（延迟/显存/权限）不变的前提下，优化不会引入不可接受的副作用。",
            "rationale": "约束是研究可部署性的边界。",
            "falsification": "任一硬约束被违反，或副作用无法用证据界定。",
        },
    ]
    if research_type == "exploratory_research":
        hypotheses = [
            {
                "statement": "当前问题可以收敛为至少一个可证伪的研究假设。",
                "rationale": "探索性研究的第一阶段目标是形成协议，而不是宣称结论。",
                "falsification": "证据不足以形成可测量假设，需要继续探索或缩小问题。",
            }
        ]
    harness_status = {p: verified_transports(p) for p in PRODUCTS}
    gpu_available = False
    gpu_note = "未检测"
    try:
        from .. import resources as res

        gpu = res.gpu_sample()
        gpu_available = bool(gpu.get("available"))
        gpu_note = f"{gpu.get('name')} {gpu.get('mem_total_mib')}MiB, used={gpu.get('mem_used_mib')}MiB" if gpu_available else "GPU 不可用"
    except Exception:
        pass
    feasibility_status = "feasible_with_risks"
    feasibility_reasons = [
        "本计划由本地规则模板生成，未调用模型；包含明确假设与未验证项。",
        f"Harness 已验证通道：{ {k: v for k, v in harness_status.items() if v} or '无'}。",
        f"GPU：{gpu_note}。",
    ]
    if research_type == "prompt_agent_optimization" and not any(harness_status.values()):
        feasibility_status = "not_feasible"
        feasibility_reasons.append("Prompt/Agent 研究需要已验证 Harness；当前没有可用通道，预检会阻塞。")
    if research_type == "model_optimization" and not gpu_available:
        feasibility_status = "not_feasible"
        feasibility_reasons.append("模型优化需要可用 GPU；当前不可用。")
    risks = [
        {"risk": "评估器与数据集契约不一致", "impact": "指标不可比或评估失败", "mitigation": "预检运行评估器自检并校验全部声明指标"},
        {"risk": "搜索过拟合 dev", "impact": "holdout 不确认", "mitigation": "受保护 holdout 只评估一次 + 统计验证"},
        {"risk": "外部 Harness/评审通道未验证", "impact": "无法自动执行", "mitigation": "保留草稿并明确阻塞原因，不伪造进度"},
    ]
    if resources["gpu_budget_mib"] > 0:
        risks.append({"risk": "显存不足或 GPU 争用", "impact": "训练中断", "mitigation": "预检按实时显存准入并串行调度"})
    plan = {
        "understanding": (
            f"将研究需求「{question}」归为「{profile['label']}」。"
            f"计划先建立可验证的数据/基线/评估契约，再进行受控实验；当前目标为：{'；'.join(objectives)}。"
        ),
        "task_type": research_type,
        "feasibility": {"status": feasibility_status, "reasons": feasibility_reasons},
        "gaps": [
            "研究准备阶段需要确认数据集的实际可用性、许可与 SHA-256。",
            "Baseline 必须在准备阶段真实执行并记录测量值。",
            "Evaluator 必须在预检中通过可执行性自检。",
        ] + ([f"补充要求尚未结构化：{instructions}"] if instructions.strip() else []),
        "routes": routes,
        "dataset": dataset,
        "baseline": baseline,
        "evaluation": {
            "evaluator": protocol["research"]["evaluation"].get("evaluator") or {},
            "mode": protocol["research"]["evaluation"].get("mode", "single"),
            "metrics": metrics,
            "validation": protocol["research"]["evaluation"].get("validation") or {},
            "holdout": protocol["research"]["evaluation"].get("holdout") or {},
            "constraints": protocol["research"]["evaluation"].get("constraints") or [],
        },
        "optimization": {
            "primary_metric": primary.get("name"),
            "direction": primary.get("direction", "maximize"),
            "minimum_improvement": primary.get("minimum_improvement", 0.01),
            "improvement_type": primary.get("improvement_type", "absolute"),
        },
        "strategy": protocol["research"].get("strategy") or {},
        "hypotheses": hypotheses,
        "resources": {
            "execution_profile": resources["execution_profile"],
            "routing_strategy": resources["routing_strategy"],
            "max_concurrency": resources["max_concurrency"],
            "token_budget": resources["token_budget"],
            "task_budget": resources["task_budget"],
            "experiment_budget": resources["experiment_budget"],
            "preparation_budget": resources["preparation_budget"],
            "wall_time_hours": resources["wall_time_hours"],
            "cpu_budget_cores": resources["cpu_budget_cores"],
            "gpu_budget_mib": resources["gpu_budget_mib"],
            "memory_budget_gb": resources["memory_budget_gb"],
            "per_experiment_timeout_s": resources["per_experiment_timeout_s"],
            "max_retries": resources["max_retries"],
            "no_progress_threshold": resources["no_progress_threshold"],
            "stop_conditions": resources["stop_conditions"],
        },
        "risks": risks,
        "assumptions": [
            "研究目标可以在当前单机资源与权限边界内被拆解为可测量任务。",
            "数据使用符合其许可；平台不会自动下载未授权数据。",
            "任何外部评审或 Harness 结果都必须附带可核验证据。",
        ],
        "uncertainties": [
            "数据集可用性与许可尚未验证。",
            "Baseline 与 Evaluator 的可执行性尚未经过预检。",
            "外部评审通道（若有）尚未验证。",
        ],
        "literature": [],
        "definition": {
            "background": definition.get("background", ""),
            "question": question,
            "objectives": objectives,
            "deliverables": definition.get("deliverables") or [],
        },
    }
    return plan


def validate_plan(plan: dict[str, Any]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    try:
        model = PlannerPlan.model_validate(plan)
    except ValidationError as exc:
        return None, [
            {"path": ".".join(str(x) for x in err["loc"]), "message": err["msg"], "severity": "error"}
            for err in exc.errors()
        ]
    out = model.model_dump()
    issues: list[dict[str, Any]] = []
    if out.get("task_type") not in RESEARCH_TYPES:
        issues.append({"path": "task_type", "message": "未知研究类型", "severity": "error"})
    if not out.get("hypotheses"):
        issues.append({"path": "hypotheses", "message": "计划至少需要一个假设", "severity": "error"})
    for i, h in enumerate(out.get("hypotheses") or []):
        if not h.get("falsification"):
            issues.append({"path": f"hypotheses[{i}].falsification", "message": "假设缺少可证伪标准", "severity": "error"})
    if not out.get("evaluation") or not out["evaluation"].get("metrics"):
        issues.append({"path": "evaluation.metrics", "message": "计划缺少评估指标", "severity": "error"})
    for i, ref in enumerate(out.get("literature") or []):
        url = str(ref.get("url") or "")
        if not (url.startswith("http://") or url.startswith("https://")):
            issues.append({"path": f"literature[{i}].url", "message": "文献必须提供真实可核验 URL", "severity": "error"})
    return out, issues


def _run_view(run: dict[str, Any]) -> dict[str, Any]:
    run["request"] = db.json_load(run.pop("request_json"), {})
    run["plan"] = db.json_load(run.pop("plan_json"), {})
    run["validation"] = db.json_load(run.pop("validation_json"), {})
    return run


def get_run(project_id: str, run_id: str) -> dict[str, Any] | None:
    run = db.query_one("SELECT * FROM planner_runs WHERE id=? AND project_id=?", (run_id, project_id))
    if not run:
        return None
    run = _run_view(run)
    if run.get("state") in {"waiting_for_harness", "queued"} and run.get("task_id"):
        _sync_task(run)
        run = _run_view(db.query_one("SELECT * FROM planner_runs WHERE id=?", (run_id,)))
    return run


def _sync_task(run: dict[str, Any]) -> None:
    task = db.query_one("SELECT * FROM agent_tasks WHERE id=?", (run["task_id"],))
    if not task:
        return
    state = task["state"]
    if state == "COMPLETED":
        result = db.json_load(task.get("result_json"), {})
        structured = result.get("structured_result") or {}
        plan = structured.get("plan") if isinstance(structured.get("plan"), dict) else structured
        validated, issues = validate_plan(plan)
        if validated and not [x for x in issues if x.get("severity") == "error"]:
            db.get_conn().execute(
                "UPDATE planner_runs SET state='completed', plan_json=?, validation_json=?, updated_at=? WHERE id=?",
                (db.json_dump(validated), db.json_dump({"valid": True, "issues": issues}), now_iso(), run["id"]),
            )
        else:
            db.get_conn().execute(
                "UPDATE planner_runs SET state='invalid', validation_json=?, error=?, updated_at=? WHERE id=?",
                (db.json_dump({"valid": False, "issues": issues}), "Planner 输出未通过 Schema Validation", now_iso(), run["id"]),
            )
    elif state in {"FAILED", "CANCELLED"}:
        db.get_conn().execute(
            "UPDATE planner_runs SET state=?, error=?, updated_at=? WHERE id=?",
            (state.lower(), "Harness 任务失败或取消", now_iso(), run["id"]),
        )
    elif state == "NEEDS_REVIEW":
        db.get_conn().execute(
            "UPDATE planner_runs SET state='needs_review', error=?, updated_at=? WHERE id=?",
            ("Harness 结果需要人工复核", now_iso(), run["id"]),
        )


def start_run(
    project: dict[str, Any],
    *,
    mode: str,
    provider: str | None,
    instructions: str,
    created_by: str | None,
) -> dict[str, Any]:
    pid = project["id"]
    research_type = project.get("research_type") or "algorithm_optimization"
    if project.get("protocol_frozen_at"):
        raise ValueError("协议已冻结，不能重新生成；请创建新项目或新分支")
    prep = normalize_resources(db.json_load(project.get("resources_json"), {}), research_type)["preparation_budget"]
    used = db.query_one("SELECT COUNT(*) AS n FROM planner_runs WHERE project_id=?", (pid,))["n"]
    if used >= max(1, int(prep.get("planner_runs", 4))):
        raise ValueError(f"准备阶段 Planner 次数已用尽（{used}/{prep.get('planner_runs')}）")
    run_id = new_id("plan")
    now = now_iso()
    request = {"instructions": instructions.strip()[:4000], "definition": _current_definition(project)}
    if mode == "deterministic":
        plan = _deterministic_plan(project, instructions)
        validated, issues = validate_plan(plan)
        state = "completed" if validated and not [x for x in issues if x.get("severity") == "error"] else "invalid"
        with db.tx() as conn:
            conn.execute(
                "INSERT INTO planner_runs(id,project_id,provider,mode,state,request_json,plan_json,validation_json,task_id,error,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, pid, "local", mode, state, db.json_dump(request),
                 db.json_dump(validated or plan), db.json_dump({"valid": state == "completed", "issues": issues}),
                 None, None if state == "completed" else "计划未通过 Schema Validation", now, now),
            )
            from ..events import emit_on

            emit_on(conn, "PLANNER_PLAN_GENERATED", project_id=pid, payload={
                "run_id": run_id, "mode": mode, "provider": "local", "state": state,
            })
        return get_run(pid, run_id) or {}
    if mode != "harness":
        raise ValueError("mode must be harness or deterministic")
    chosen, transport = choose_provider(provider)
    if not chosen:
        with db.tx() as conn:
            conn.execute(
                "INSERT INTO planner_runs(id,project_id,provider,mode,state,request_json,plan_json,validation_json,task_id,error,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, pid, provider, mode, "blocked", db.json_dump(request), "{}", "{}", None, transport, now, now),
            )
            from ..events import emit_on

            emit_on(conn, "PLANNER_BLOCKED", project_id=pid, severity="warning", payload={
                "run_id": run_id, "reason": transport,
            })
        return get_run(pid, run_id) or {}
    prompt = (
        PLANNER_PROMPT
        + "\n\n## 用户研究需求\n"
        + f"- 项目：{project['name']}\n"
        + f"- 研究类型：{research_type}\n"
        + f"- 研究问题：{request['definition'].get('question') or '未填写'}\n"
        + f"- 研究背景：{request['definition'].get('background') or '未填写'}\n"
        + f"- 研究目标：{request['definition'].get('objectives') or []}\n"
        + (f"- 补充要求：{request['instructions']}\n" if request["instructions"] else "")
        + "\n## 环境上下文（只能使用这里已有的事实）\n"
        + db.json_dump(_context(project))
        + "\n\n请输出 JSON。把最终计划放在 structured_result.plan 字段。"
    )
    try:
        task = create_task(
            pid, role="research_planner", provider=chosen, objective=prompt,
            mode=transport or "file", created_by=created_by,
        )
    except BridgeError as exc:
        raise ValueError(str(exc)) from exc
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO planner_runs(id,project_id,provider,mode,state,request_json,plan_json,validation_json,task_id,error,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, pid, chosen, mode, "waiting_for_harness", db.json_dump({**request, "prompt": prompt}),
             "{}", "{}", task["task_id"], None, now, now_iso()),
        )
        from ..events import emit_on

        emit_on(conn, "PLANNER_TASK_QUEUED", project_id=pid, task_id=task["task_id"], payload={
            "run_id": run_id, "provider": chosen, "transport": transport,
        })
    return get_run(pid, run_id) or {}


def apply_run(project: dict[str, Any], run_id: str) -> dict[str, Any]:
    run = db.query_one("SELECT * FROM planner_runs WHERE id=? AND project_id=?", (run_id, project["id"]))
    if not run:
        raise KeyError("planner run not found")
    if run["state"] != "completed":
        raise ValueError(f"planner run is {run['state']}; only completed plans can be applied")
    plan = db.json_load(run["plan_json"], {})
    research_type = project.get("research_type") or plan.get("task_type") or "algorithm_optimization"
    current = db.json_load(project.get("protocol_json"), {})
    merged = merge_plan_into_protocol(
        current, plan, research_type, run_id=run_id,
        mode="harness" if run["mode"] == "harness" else "deterministic_template",
    )
    definition = merged.get("definition") or {}
    if plan.get("definition", {}).get("question"):
        definition["question"] = plan["definition"]["question"]
    if plan.get("definition", {}).get("objectives"):
        definition["objectives"] = plan["definition"]["objectives"]
    merged["definition"] = definition
    merged["provenance"] = {
        **(merged.get("provenance") or {}),
        "planner": "harness" if run["mode"] == "harness" else "deterministic_template",
        "generated_at": now_iso(),
        "planner_run_id": run_id,
        "provider": run.get("provider"),
        "assumptions": plan.get("assumptions") or [],
        "uncertainties": plan.get("uncertainties") or [],
        "interactions": (merged.get("provenance") or {}).get("interactions") or [],
        "feasibility": plan.get("feasibility") or {},
        "gaps": plan.get("gaps") or [],
    }
    resources = normalize_resources(db.json_load(project.get("resources_json"), {}), research_type)
    if plan.get("resources"):
        for key, val in plan["resources"].items():
            if key in resources and val is not None:
                resources[key] = val
    from .lifecycle import advance_to  # local: avoid import cycle at module import

    with db.tx() as conn:
        conn.execute(
            "UPDATE projects SET protocol_json=?, resources_json=?, updated_at=? WHERE id=?",
            (db.json_dump(merged), db.json_dump(normalize_resources(resources, research_type)), now_iso(), project["id"]),
        )
        conn.execute(
            "UPDATE planner_runs SET state='applied', updated_at=? WHERE id=?",
            (now_iso(), run_id),
        )
        try:
            advance_to(conn, project["id"], "DESIGNING", phase="protocol_drafted", reason="planner plan applied")
        except ValueError:
            pass
        from ..events import emit_on

        emit_on(conn, "PLANNER_PLAN_APPLIED", project_id=project["id"], payload={
            "run_id": run_id, "mode": run["mode"], "provider": run.get("provider"),
        })
    return db.json_load(db.query_one("SELECT protocol_json FROM projects WHERE id=?", (project["id"],))["protocol_json"], {})


def list_runs(project_id: str) -> list[dict[str, Any]]:
    rows = db.query("SELECT * FROM planner_runs WHERE project_id=? ORDER BY created_at DESC LIMIT 50", (project_id,))
    for r in rows:
        if r["state"] in {"waiting_for_harness", "queued"} and r.get("task_id"):
            _sync_task(r)
    rows = db.query("SELECT * FROM planner_runs WHERE project_id=? ORDER BY created_at DESC LIMIT 50", (project_id,))
    return [_run_view(r) for r in rows]