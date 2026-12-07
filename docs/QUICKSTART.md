# Research Quickstart（P0 一键编排）

Status: implemented on 2026-12-06. This is the orchestration layer that turns
one Markdown upload into a project, review/confirmation, protocol freeze,
preparation, preflight and (when possible) a running study.

It does **not** bypass the scientific field gate, preflight, holdout protection
or the evidence rules. Missing resources produce a concrete blocker list, not a
fabricated run.

## 1. What one call does

```text
Markdown file
  -> create import project
  -> spec import (deterministic or agent-first)
  -> wait for Agent (optionally)
  -> confirm (only if validation has no hard errors)
  -> freeze protocol
  -> prepare + preflight
  -> start (only if READY and the executor supports the protocol)
```

For a rule-router protocol with all resources built in, this reaches
`BASELINING` in one call. For the original video-editing `program.md`, the
protocol is correctly extracted, but the study stops at `DESIGNING` /
`BLOCKED` because the dataset generator, Greedy Baseline command and custom
evaluator authorization are still preparation work.

## 2. API

### Create and drive

```http
POST /api/research/quickstart
Content-Type: application/json

{
  "files": [{"filename": "program.md", "content": "..."}],
  "mode": "deterministic | agent_first",
  "allow_external_transfer": false,
  "provider": "qwen_work",
  "start": true,
  "wait_seconds": 0
}
```

- `mode="agent_first"` requires `allow_external_transfer=true`; otherwise 400.
- `wait_seconds` (0-600) waits for a queued Agent task before returning.
- The response is `{"quickstart": {...}}` with:
  - `project_id`, `job_id`, `project_state`, `job_state`
  - `started`, `waiting_for_agent`
  - `readiness`: `ready`, `blocking`, `confirm_required`, `warnings`,
    `preparation`, `semantic_status`, `task_id`, `preflight_passed`
  - `summary`: name, primary metric, direction, threshold, dataset, baseline,
    evaluator, metrics count, budgets, enabled harnesses
  - `error`: the concrete reason when confirmation/freeze/start stopped.

### Resume an agent-first or interrupted quickstart

```http
POST /api/research/{project_id}/quickstart/resume

{
  "start": true,
  "wait_seconds": 30
}
```

This is the normal second step when the first call returned
`waiting_for_agent=true`: the Agent worker claims/submits the import task, then
resume waits for it, confirms the draft, freezes/prepares and starts if READY.

## 3. CLI

```powershell
# deterministic: one call to READY/BASELINING
.\.venv\Scripts\python.exe -m auto_research.cli research "program.md" --mode deterministic --start

# agent-first: queue the Agent task and return immediately
.\.venv\Scripts\python.exe -m auto_research.cli research "program.md" `
  --mode agent-first --allow-external-transfer --provider qwen_work `
  --start --wait-seconds 0 --json

# after the Agent worker submits, continue
.\.venv\Scripts\python.exe -m auto_research.cli research-resume <project_id> `
  --start --wait-seconds 30 --json
```

`research` exits 0 when it started or is waiting for an Agent; it exits 1 when
it stopped with a blocker/error. `--json` prints the same payload as the API.

## 4. Blocking semantics

The quickstart stops with `started=false` and a non-empty `readiness.blocking`
when:

- the scientific gate rejects a default/missing/conflicting scientific field;
- the Agent task is still queued (`agent.pending`);
- the protocol is confirmed but cannot be frozen because a baseline command or
  evaluator authorization is missing (the preparation plan is shown);
- preparation/preflight fails (dataset, baseline, evaluator, GPU, budget,
  permissions, holdout);
- the executor only supports `rule_router` and the protocol uses a custom
  evaluator (the error says so; it does not start a wrong demo).

A `DESIGNING` result with preparation blockers is intentional: the protocol is
confirmed, but the platform will not freeze or run until the resources exist.

## 4.1 可视化入口

- 左侧导航新增 **一键研究**（`/quickstart`）。
- 研究项目页新增 **一键研究** 主按钮。
- 页面上传 Markdown（可附加 YAML/JSON），选择确定性 / Agent-first、外部传输授权、
  Provider、启动开关与等待秒数；结果卡展示研究摘要、阻塞项、Agent 任务号，并支持
  “等待并继续”和“打开项目”。
- 项目卡片显示主指标；项目详情总览使用协议主指标，而不是固定 `macro-F1`；
  Generic 项目的 holdout 分数、基线指标和方向（maximize/minimize）均可展示。

## 5. Regression evidence

- `tests/test_quickstart.py`:
  - deterministic quickstart reaches `BASELINING` in one call;
  - API quickstart does the same through FastAPI;
  - `agent_first` without external-transfer authorization is rejected;
  - CLI `research --no-start --json` produces a READY project;
  - original `C:\Users\Admin\Desktop\program.md` through agent-first:
    initial `waiting_for_agent=true`, real broker claim/submit, resume returns
    `quality_score / maximize / 0.5 / 120 / 72-24-24 / Greedy Baseline /
    command.custom / 12 / 1h / 180s / 3 harnesses`, with preparation blockers
    and no false start.
- Real CLI acceptance on 2026-12-06:
  project `prj_528117703d82` (archived), job `impspec_ea686220c872`,
  qwen_work task `task_54a2303e72d2`; `research-resume` returned
  `DESIGNING` with dataset-generator and baseline preparation blockers and the
  correct `quality_score` summary.
- 全套 `pytest`: 62 项通过/跳过（5 项既有 skip）。

## 6. Limitations

- Agent-first is not auto-triggered; a verified worker must claim the task.
- One call cannot create missing dataset/baseline/evaluator implementations.
  Those remain preparation work (P2).
- `start` still requires a frozen protocol, a passing preflight and the
  currently verified executor (`rule_router`). Other protocols return a clear
  blocker instead of running the wrong demo.
- The quickstart is orchestration only; it does not change the evidence,
  holdout or budget rules.
- Generic command projects (`execution_adapter=command`) use the same start
  gate; their engine path and contract are documented in `GENERIC_ENGINE.md`.