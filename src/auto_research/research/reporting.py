from __future__ import annotations

import json
from typing import Any

from .. import budget, db
from ..config import now_iso


_STATE_LABELS = {"READY": "就绪", "BASELINING": "基线测量", "RUNNING": "运行中", "PAUSED": "已暂停",
                 "BLOCKED": "已阻塞", "FINALIZING": "收尾中", "COMPLETED": "已完成", "STOPPED": "已停止",
                 "FAILED": "失败", "DRAFT": "草稿", "READY_FOR_RUN": "就绪"}


def _state_label(v: Any) -> str:
    return _STATE_LABELS.get(str(v), str(v or "—"))


def _decision_label(v: Any) -> str:
    return {"accept": "接受", "accept_provisional": "临时接受", "reject": "拒绝",
            "investigate": "继续调查", "retry": "重试"}.get(str(v), str(v or "—"))


def _finding_status(v: Any) -> str:
    return {"verified": "已验证", "provisional": "临时", "refuted": "已反驳"}.get(str(v), str(v or "—"))


def _fmt(v: Any, digits: int = 4) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{digits}f}"
    return str(v)


def generate_report(project_id: str) -> dict[str, Any]:
    p = db.query_one("SELECT * FROM projects WHERE id=?", (project_id,))
    if not p:
        raise KeyError(project_id)
    if db.json_load(p["config_json"], {}).get("execution_adapter") == "command":
        from .generic_reporting import generate_generic_report

        return generate_generic_report(p)
    goal = db.json_load(p["goal_json"], {})
    config = db.json_load(p["config_json"], {})
    baseline = db.json_load(p["baseline_json"], {})
    final = db.json_load(p["final_json"], {})
    branch = db.query_one("SELECT * FROM branches WHERE id=?", (p["current_branch_id"],))
    plans = db.query(
        """SELECT pl.*, r.id AS run_id, r.state AS run_state, r.commit_ref, r.duration_s,
                  res.id AS result_id, res.baseline_score, res.candidate_score, res.improvement,
                  res.statistical_confidence, res.evaluation_valid, res.constraints_satisfied,
                  d.decision, d.reason
           FROM experiment_plans pl
           LEFT JOIN experiment_runs r ON r.experiment_id=pl.id
           LEFT JOIN experiment_results res ON res.run_id=r.id
           LEFT JOIN decisions d ON d.experiment_id=pl.id
           WHERE pl.project_id=? ORDER BY pl.created_at ASC""",
        (project_id,),
    )
    exps = [x for x in plans if x["status"] not in {"final_verification"}]
    accepted = [x for x in exps if x.get("decision") in {"accept", "accept_provisional"}]
    rejected = [x for x in exps if x.get("decision") in {"reject", "investigate"}]
    failed = [x for x in exps if x.get("run_state") in {"failed", "timeout", "interrupted"}]
    findings = db.query("SELECT * FROM findings WHERE project_id=? ORDER BY created_at ASC", (project_id,))
    hyps = db.query("SELECT * FROM hypotheses WHERE project_id=? ORDER BY created_at ASC", (project_id,))
    bstat = budget.budget_status(p)
    report = final.get("report") if isinstance(final.get("report"), dict) else {}
    best_run = db.query_one(
        """SELECT r.id FROM experiment_runs r JOIN experiment_plans pl ON pl.id=r.experiment_id
           WHERE r.project_id=? AND pl.id=? ORDER BY r.created_at DESC LIMIT 1""",
        (project_id, p["best_experiment_id"] or ""),
    )
    now = now_iso()

    lines: list[str] = []
    lines.append(f"# 研究报告 — {p['name']}")
    lines.append("")
    lines.append(f"生成时间：`{now}` · 项目：`{p['id']}` · 状态：**{_state_label(p['state'])}**")
    lines.append("")
    lines.append("## 执行摘要")
    lines.append("")
    if final.get("holdout", {}).get("valid"):
        h = final["holdout"]
        verdict = "holdout 验证通过" if h.get("verified") else "holdout 已执行但未达到验证门槛"
        lines.append(
            f"在固定 dev 划分上完成 {len(exps)} 个真实实验，接受 {len(accepted)} 个、拒绝 {len(rejected)} 个。"
            f"冻结方案后执行一次 holdout 验证：baseline macro-F1 **{_fmt(h['baseline'].get('macro_f1'))}** → "
            f"candidate **{_fmt(h['candidate'].get('macro_f1'))}**（Δ={_fmt(h.get('improvement'))}）。{verdict}。"
        )
    else:
        lines.append(
            f"项目状态为 **{_state_label(p['state'])}**，已完成 {len(exps)} 个实验；尚无有效的 holdout 最终验证结果。"
            "不得将 dev 指标宣称为最终泛化结论。"
        )
    lines.append("")
    lines.append("## 目标与非目标")
    lines.append("")
    lines.append(f"- 目标：{goal.get('objective', '—')}")
    for ng in goal.get("non_goals", []):
        lines.append(f"- 非目标：{ng}")
    lines.append(f"- 主指标：`{goal.get('primary_metric', '—')}`（最大化）")
    lines.append(f"- 成功标准：{goal.get('success_criteria', '—')}")
    lines.append(f"- 允许修改：{', '.join(goal.get('allowed_changes', [])) or '—'}")
    lines.append("")
    lines.append("## 方法与复现")
    lines.append("")
    lines.append(f"- 评估器：`{(config.get('evaluation') or {}).get('profile', '—')}`")
    lines.append(f"- 数据集：`{baseline.get('dataset', {}).get('name', '—')}` · 哈希 `{baseline.get('dataset', {}).get('sha256', '—')}`")
    lines.append(f"- 数据划分：开发集用于迭代；留出集只在冻结方案后使用一次。")
    lines.append(f"- 基线配置：`{config.get('baseline', '—')}` · 实测开发集 macro-F1 **{_fmt(baseline.get('score'))}**")
    lines.append(f"- 搜索上限：{config.get('strategy', {}).get('max_candidates', '—')} 个候选；验证种子：{db.json_load(p['config_json'], {}).get('evaluation', {}).get('verification_seeds', [11, 29, 47])}")
    if best_run:
        lines.append(f"- 复现命令：`autoresearch reproduce --run {best_run['id']}`")
    lines.append("")
    lines.append("## 实验历史")
    lines.append("")
    lines.append("| # | 假设 / 变异 | 开发集基线 | 开发集候选 | Δ | p 值 | 决策 | 提交 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for i, e in enumerate(exps, 1):
        lines.append(
            f"| {i} | {e['name']} | {_fmt(e.get('baseline_score'))} | {_fmt(e.get('candidate_score'))} | "
            f"{_fmt(e.get('improvement'))} | {_fmt(e.get('statistical_confidence'), 2)} | {_decision_label(e.get('decision') or e['status'])} | "
            f"`{(e.get('commit_ref') or '—')[:10]}` |"
        )
    if not exps:
        lines.append("| — | 暂无实验记录 | — | — | — | — | — | — |")
    lines.append("")
    lines.append("## 关键发现")
    lines.append("")
    if findings:
        for f in findings:
            lines.append(f"- **[{_finding_status(f['status'])}]** {f['title']} — {f['statement']}（置信度 {_fmt(f['confidence'], 2)}）")
    else:
        lines.append("- 暂无已验证发现。")
    lines.append("")
    lines.append("## 失败 / 被拒绝方案")
    lines.append("")
    if rejected:
        for e in rejected:
            lines.append(f"- `{e['id']}` {e['name']} — {e.get('reason') or '已拒绝'}")
    else:
        lines.append("- 暂无记录。")
    lines.append("")
    lines.append("## 成本与资源")
    lines.append("")
    lines.append(f"- 实验数：{bstat['experiments_used']} / {bstat['limits']['max_experiments']}")
    lines.append(f"- 智能体任务：{bstat['agent_tasks_used']} / {bstat['limits']['max_agent_tasks']}")
    lines.append(f"- 运行时长：{bstat['runtime_hours_used']} h / {bstat['limits']['max_runtime_hours']} h")
    lines.append(f"- 观测 Token：输入 {bstat['tokens_input']} / 输出 {bstat['tokens_output']}（来源：{('客户端报告' if bstat['tokens_observed'] else '未知 / 无 Harness 用量')}）")
    lines.append(f"- 额外付费成本：{bstat['cost_usd']} USD（预算 {bstat['limits']['max_additional_paid_cost']}）")
    lines.append("")
    lines.append("## 最佳方案")
    lines.append("")
    if accepted:
        best = accepted[-1]
        lines.append(f"- 实验：`{best['id']}` — {best['name']}")
        lines.append(f"- 开发集 macro-F1：**{_fmt(best.get('candidate_score'))}**（基线 {_fmt(best.get('baseline_score'))}）")
        lines.append(f"- 提交：`{best.get('commit_ref') or '—'}`")
        lines.append(f"- 最终留出集：**{_fmt(final.get('holdout', {}).get('candidate', {}).get('macro_f1'))}** "
                     f"（留出验证：{'通过' if final.get('holdout', {}).get('verified', False) else '未通过'}）")
        lines.append(f"- 候选配置工件：见实验 `{best['id']}` 的 artifacts。")
    else:
        lines.append("- 没有候选被接受；基线仍是保留方案。")
    lines.append("")
    lines.append("## 限制")
    lines.append("")
    for lim in [
        "本项目的指标来自确定性合成数据与固定规则评估器，不代表任何外部模型能力。",
        "Holdout 只在方案冻结后执行一次；未执行时，所有 dev 改进均为临时结论。",
        "单机进程隔离，无容器/VM 级沙箱；当前实验仅接受数据型候选，不执行候选代码。",
        "GPU 仅完成驱动级内核冒烟测试，未用于本项目训练/推理。",
        "三个桌面 Harness 的自动触发尚未完成用户侧 PoC 验证；相关能力不参与本报告结论。",
    ]:
        lines.append(f"- {lim}")
    lines.append("")
    lines.append("## 后续建议")
    lines.append("")
    lines.append("- 在用户授权下完成 WorkBuddy / 千问工作 / 豆包工作的 MCP Pull 或文件交接 PoC。")
    lines.append("- 为 Prompt/Workflow 研究接入真实 Harness 输出与独立 LLM-as-a-Judge（盲测、重复评分）。")
    lines.append("- 如需代码型实验，先安装并验证容器/受限用户隔离与 Git Worktree 流程。")
    lines.append("")
    markdown = "\n".join(lines)
    return {"markdown": markdown, "project_id": project_id, "generated_at": now}