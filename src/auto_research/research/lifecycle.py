"""Extended research lifecycle: stage metadata and safe stage advancement."""
from __future__ import annotations

import sqlite3
from collections import deque
from typing import Any

from ..state import PROJECT_TRANSITIONS, TERMINAL_STATES, set_project_state

STAGE_ORDER = [
    "DRAFT", "SCOPING", "DESIGNING", "REVIEW_REQUIRED", "PREPARING", "VALIDATING",
    "READY", "BASELINING", "RUNNING", "VERIFYING", "COMPLETED",
]

STATE_SPECS: dict[str, dict[str, Any]] = {
    "DRAFT": {
        "label": "草稿",
        "group": "design",
        "description": "刚创建的研究草稿，尚未开始研究设计。",
        "entry": "用户创建草稿",
        "exit": "开始定义/规划/导入后进入 SCOPING",
        "actions": ["edit", "generate_plan", "import", "cancel"],
    },
    "SCOPING": {
        "label": "问题界定",
        "group": "design",
        "description": "分析研究需求、资源与可行性，识别未明确问题。",
        "entry": "研究定义已开始填写",
        "exit": "形成研究目标与候选路线",
        "actions": ["edit", "generate_plan", "import", "cancel"],
    },
    "DESIGNING": {
        "label": "协议设计",
        "group": "design",
        "description": "设计数据集、Baseline、Evaluator、指标与资源预算。",
        "entry": "已生成或填写协议草案",
        "exit": "协议通过结构校验并提交审核",
        "actions": ["edit", "generate_plan", "import", "run_preflight", "cancel"],
    },
    "REVIEW_REQUIRED": {
        "label": "等待协议审核",
        "group": "review",
        "description": "协议已完整，等待用户确认冻结。",
        "entry": "协议校验通过并提交审核",
        "exit": "用户确认冻结或退回设计",
        "actions": ["review", "edit", "freeze", "run_preflight", "cancel"],
    },
    "PREPARING": {
        "label": "研究准备",
        "group": "prepare",
        "description": "生成工件、准备数据/基线/评估器并执行准备实验。",
        "entry": "协议已冻结",
        "exit": "准备完成进入校验",
        "actions": ["prepare", "cancel"],
    },
    "VALIDATING": {
        "label": "预检验证",
        "group": "prepare",
        "description": "执行 Preflight Check：数据、基线、评估器、GPU、预算与权限。",
        "entry": "准备阶段完成",
        "exit": "全部硬检查通过进入 READY，否则 BLOCKED",
        "actions": ["run_preflight", "cancel"],
    },
    "READY": {
        "label": "准备就绪",
        "group": "run",
        "description": "协议已冻结且预检通过，可以启动正式研究。",
        "entry": "预检通过",
        "exit": "启动后进入 BASELINING",
        "actions": ["start", "run_preflight", "cancel"],
    },
    "BASELINING": {
        "label": "基线测量",
        "group": "run",
        "description": "在正式搜索前测量受保护的 Baseline。",
        "entry": "研究已启动",
        "exit": "基线完成进入 RUNNING",
        "actions": ["pause", "stop"],
    },
    "RUNNING": {
        "label": "正式研究",
        "group": "run",
        "description": "候选实验循环；评估器与 holdout 保持隔离。",
        "entry": "基线完成",
        "exit": "预算/停止条件触发进入 VERIFYING",
        "actions": ["pause", "stop", "finalize"],
    },
    "VERIFYING": {
        "label": "结果验证",
        "group": "run",
        "description": "冻结最优方案并执行一次 holdout / 独立验证。",
        "entry": "搜索停止",
        "exit": "验证完成进入 COMPLETED",
        "actions": ["pause", "stop"],
    },
    "PAUSED": {
        "label": "已暂停",
        "group": "run",
        "description": "研究暂停；未完成状态保留在数据库。",
        "entry": "用户暂停",
        "exit": "继续或停止",
        "actions": ["resume", "stop", "cancel"],
    },
    "BLOCKED": {
        "label": "已阻塞",
        "group": "run",
        "description": "缺少已验证能力或预检失败；草稿与配置保留。",
        "entry": "预检失败或执行环境缺失",
        "exit": "修复后重新预检或继续设计",
        "actions": ["edit", "run_preflight", "prepare", "resume", "cancel"],
    },
    "COMPLETED": {
        "label": "已完成",
        "group": "terminal",
        "description": "研究完成，报告与证据已归档。",
        "entry": "最终验证完成",
        "exit": "—",
        "actions": ["archive"],
    },
    "CANCELLED": {
        "label": "已取消",
        "group": "terminal",
        "description": "研究被用户取消；证据不会删除。",
        "entry": "用户取消",
        "exit": "—",
        "actions": ["archive"],
    },
}

DESIGN_STATES = {"DRAFT", "SCOPING", "DESIGNING", "REVIEW_REQUIRED", "BLOCKED"}
EDITABLE_STATES = {"DRAFT", "SCOPING", "DESIGNING", "REVIEW_REQUIRED", "BLOCKED"}


def state_spec(state: str) -> dict[str, Any]:
    spec = STATE_SPECS.get(state)
    if spec:
        return {"state": state, **spec}
    return {
        "state": state,
        "label": state,
        "group": "execution",
        "description": "研究执行阶段的内部状态。",
        "actions": [],
    }


def lifecycle_view(state: str) -> dict[str, Any]:
    return {
        "current": state_spec(state),
        "stages": [state_spec(s) for s in STAGE_ORDER],
        "design_states": sorted(DESIGN_STATES),
        "terminal": state in TERMINAL_STATES,
    }


def _path(from_state: str, target: str) -> list[str]:
    if from_state == target:
        return []
    queue: deque[tuple[str, list[str]]] = deque([(from_state, [])])
    seen = {from_state}
    while queue:
        node, path = queue.popleft()
        for nxt in PROJECT_TRANSITIONS.get(node, set()):
            if nxt in seen:
                continue
            if nxt == target:
                return [*path, nxt]
            seen.add(nxt)
            queue.append((nxt, [*path, nxt]))
    raise ValueError(f"no legal lifecycle path {from_state} -> {target}")


def advance_to(conn: sqlite3.Connection, project_id: str, target: str,
               phase: str | None = None, reason: str | None = None) -> list[str]:
    """Advance through legal intermediate states, returning the visited path."""
    row = conn.execute("SELECT state FROM projects WHERE id=?", (project_id,)).fetchone()
    if not row:
        raise KeyError(project_id)
    current = row["state"]
    if current == target:
        if phase:
            conn.execute("UPDATE projects SET phase=?, updated_at=? WHERE id=?", (phase, _now(), project_id))
        return []
    steps = _path(current, target)
    visited = []
    for i, state in enumerate(steps):
        set_project_state(
            conn, project_id, state,
            phase=phase if i == len(steps) - 1 else None,
            reason=reason,
        )
        visited.append(state)
    return visited


def _now() -> str:
    from ..config import now_iso

    return now_iso()