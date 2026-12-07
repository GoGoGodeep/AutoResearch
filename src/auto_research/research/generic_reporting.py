"""Markdown report for generic command projects."""
from __future__ import annotations

import json
from typing import Any

from .. import db
from ..config import now_iso
from .schema import normalize_protocol, normalize_resources


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _decision_label(value: str | None) -> str:
    return {
        "accept": "接受", "accept_provisional": "临时接受",
        "reject": "拒绝", "investigate": "继续调查", "retry": "重试",
    }.get(str(value or ""), str(value or "—"))


def generate_generic_report(project: dict[str, Any]) -> dict[str, Any]:
    pid = project["id"]
    research_type = project.get("research_type") or "algorithm_optimization"
    protocol = normalize_protocol(db.json_load(project.get("protocol_json"), {}), research_type)
    resources = normalize_resources(db.json_load(project.get("resources_json"), {}), research_type)
    baseline = db.json_load(project.get("baseline_json"), {}) or {}
    final = db.json_load(project.get("final_json"), {}) or {}
    definition = protocol.get("definition") or {}
    research = protocol.get("research") or {}
    evaluation = research.get("evaluation") or {}
    optimization = research.get("optimization") or {}
    dataset = research.get("dataset") or {}
    baseline_spec = research.get("baseline") or {}
    evaluator = evaluation.get("evaluator") or {}
    primary = optimization.get("primary_metric")
    direction = optimization.get("direction")
    minimum = optimization.get("minimum_improvement")
    rows = db.query(
        """SELECT p.id, p.name, p.created_at, p.status, r.baseline_score, r.candidate_score,
                  r.improvement, d.decision, d.reason
           FROM experiment_plans p
           LEFT JOIN experiment_results r ON r.experiment_id=p.id
           LEFT JOIN decisions d ON d.experiment_id=p.id
           WHERE p.project_id=? ORDER BY p.created_at""",
        (pid,),
    )
    findings = db.query(
        "SELECT * FROM findings WHERE project_id=? ORDER BY created_at", (pid,)
    )
    now = now_iso()
    lines: list[str] = [
        f"# 研究报告：{definition.get('name') or project['name']}",
        "",
        f"- 项目：`{pid}`",
        f"- 状态：**{project['state']}**",
        f"- 生成时间：{now}",
        f"- 研究类型：{research_type}",
        f"- 执行适配器：`command`（项目自带 generator / baseline / evaluator）",
        "",
        "## 1. 研究问题与目标",
        "",
        definition.get("question") or "—",
        "",
    ]
    objectives = definition.get("objectives") or []
    for item in objectives:
        lines.append(f"- {item}")
    lines += [
        "",
        "## 2. 协议与评估",
        "",
        f"- 主指标：`{primary}`（{direction}，最小改进 {minimum}）",
        f"- 数据集：`{dataset.get('name')}`，{dataset.get('kind')}，size={dataset.get('size')}，split={dataset.get('split')}",
        f"- Baseline：`{baseline_spec.get('name')}`，kind={baseline_spec.get('kind')}",
        f"- Evaluator：`{evaluator.get('kind')}`，command=`{evaluator.get('command')}`",
        f"- 预算：实验 {resources.get('experiment_budget')}，时长 {resources.get('wall_time_hours')}h，"
        f"单次超时 {resources.get('per_experiment_timeout_s')}s",
        "",
        "## 3. 基线",
        "",
    ]
    if baseline:
        lines += [
            f"- 基线分数：**{_fmt(baseline.get('score'))}**",
            f"- 指标：`{json.dumps(baseline.get('metrics') or {}, ensure_ascii=False)}`",
            f"- 数据集：`{json.dumps(baseline.get('dataset') or {}, ensure_ascii=False)}`",
        ]
    else:
        lines.append("- 尚未测量基线。")
    lines += [
        "",
        "## 4. 实验记录",
        "",
        "| # | 实验 | 基线/控制 | 候选 | Δ | 决策 | 说明 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for index, row in enumerate(rows, 1):
        lines.append(
            f"| {index} | {row.get('name')} | {_fmt(row.get('baseline_score'))} | "
            f"{_fmt(row.get('candidate_score'))} | {_fmt(row.get('improvement'))} | "
            f"{_decision_label(row.get('decision'))} | {(row.get('reason') or '').replace('|', '/')[:160]} |"
        )
    lines += [
        "",
        f"- 当前最佳 dev 分数：**{_fmt(project.get('best_score'))}**",
        f"- 最佳实验：`{project.get('best_experiment_id') or '—'}`",
        "",
        "## 5. 最终 Holdout",
        "",
    ]
    holdout = (final.get("holdout") or {}) if isinstance(final, dict) else {}
    if holdout:
        lines += [
            f"- valid：{holdout.get('valid')}",
            f"- verified：{holdout.get('verified')}",
            f"- baseline：{_fmt(holdout.get('baseline_score'))}",
            f"- candidate：{_fmt(holdout.get('candidate_score'))}",
            f"- improvement：{_fmt(holdout.get('improvement'))}",
            f"- 统计方法：{holdout.get('statistical_method') or 'none'}",
        ]
        if holdout.get("reason"):
            lines.append(f"- 失败原因：{holdout.get('reason')}")
    else:
        lines.append("- 尚未执行 holdout 最终验证。")
    lines += ["", "## 6. 发现", ""]
    if findings:
        for item in findings:
            lines.append(
                f"- **{item.get('title')}**（{item.get('status')}）：{item.get('statement')}"
            )
    else:
        lines.append("- 暂无已记录的发现。")
    lines += [
        "",
        "## 7. 限制",
        "",
        "- 自定义 Evaluator 只做确定性执行；若未报告 p 值，本报告不声称统计显著性。",
        "- Candidate 为数据/配置型；项目自带的候选脚本是可信项目代码，Agent 不生成或修改 Evaluator。",
        "- Holdout 只在搜索冻结后执行一次，不依据 holdout 反馈继续调参。",
        "- 若状态为 BLOCKED/DESIGNING，报告只反映已确认的协议与评测结果，不代表正式研究已启动。",
        "",
        "## 8. 复现",
        "",
        f"- 项目：`{pid}`",
        f"- 报告从数据库生成，生成时间 {now}。",
        f"- 实验表：`experiment_plans` / `experiment_runs` / `experiment_results` / `decisions`。",
        "",
    ]
    return {"markdown": "\n".join(lines), "project_id": pid, "generated_at": now}