# Agent-first Import（P0.1）

Status: implemented on 2026-12-06. This document describes the real
agent-first import path, the source-consistency checks, and the scientific
field conflict gate.

Companion documents: `SPEC_IMPORT_V3.md`, `RESEARCH_BUILDER.md`,
`TEST_REPORT.md`.

## 1. Why

The deterministic parser works on protocol-shaped Markdown, but the original
`C:\Users\Admin\Desktop\program.md` (a prose design document) produced only
15/102 fields, misread the primary metric as `m_0`, and misread the direction
as `minimize`. Agent-first import lets a verified Harness read the whole
document, while the deterministic parser stays as an anchor and a safety net.

## 2. Flow

```text
Upload Markdown
  -> security scan
  -> deterministic extraction (all files)
  -> optional verified-Harness semantic draft (agent-first)
  -> source consistency check (P0.0)
  -> merge with priority + conflict detection
  -> scientific field gate
  -> field review
  -> confirm -> freeze -> prepare -> preflight
```

Agent-first does **not** skip security, schema validation, source locating or
conflict detection. It changes the primary reader from "section patterns" to
"Agent draft with verbatim quotes".

## 3. External transfer authorization

- `POST /api/builder/{pid}/spec-import` accepts
  `mode: "deterministic" | "agent_first"`.
- `mode="agent_first"` requires `allow_external_transfer=true`; otherwise the
  API returns 400 before creating the job.
- Documents with probable secrets are blocked with `SENSITIVE_DATA_BLOCKED`.
- Only a verified transport is used (`mcp_pull` preferred, then
  `file_handoff`). The current registry has verified `mcp_pull` for
  workbuddy / qwen_work / doubao_work and verified `file_handoff` for
  qwen_work.
- Agent-first confirmation is blocked while the task is queued, and blocked
  if the Agent result is missing/invalid; the draft is preserved.

## 4. Source consistency (P0.0)

`research/spec_import/consistency.py` checks that a candidate value is
supported by its cited source text. Strict paths:

- `research.evaluation.primary_metric`
- `research.evaluation.optimization_direction`
- `research.evaluation.minimum_improvement`
- `research.evaluation.metrics`
- `research.evaluation.evaluator.kind`
- `research.dataset.name`
- `research.dataset.kind`
- `research.dataset.split`
- `research.baseline.name`
- `research.baseline.kind`

Rules:

- an explicit/structured value that cannot be grounded is removed from the
  merge (recorded in `parsed.consistency`), so a grounded Agent value can win;
- an inferred value that cannot be grounded is kept only with
  `review_required=true`;
- an Agent metrics table that contains every metric of the explicit table with
  the same weights is preferred (it normally adds the composite primary
  metric); disagreement on weights/names remains a conflict;
- numbers support percent/decimal equivalence (25% <-> 0.25);
- enum values use explicit synonyms (maximize/最大化, command.custom/
  独立确定性 Evaluator, etc.).

## 5. Scientific fields and the conflict gate

Scientific fields are defined in `provenance.py` (`SCIENTIFIC_FIELDS`,
`SCIENTIFIC_GATE_FIELDS`, `is_scientific_field`). The gate blocks confirmation
when a scientific field is:

- `DEFAULT` or `MISSING` (a template default is not evidence);
- `INFERRED` with `review_required=true` or low confidence;
- a protected/scientific `CONFLICT` (error, not warning).

High/medium-confidence Agent values with a located verbatim quote are allowed
and reported as a warning (`scientific_agent_filled`), not silently treated as
explicit.

A user decision (`accept`/`edit`) is authoritative: merge drops the
lower-priority candidates for that path, so the conflict disappears after the
user chooses a value.

## 6. API and UI

Request body addition:

```json
{
  "files": [{"filename": "program.md", "content": "..."}],
  "allow_external_transfer": true,
  "provider": "qwen_work",
  "mode": "agent_first"
}
```

The job view exposes `source.mode`, `semantic.status`, `semantic.task_id`,
`parsed.consistency`, `review.consistency`, and `review.mode`.

The import workbench has an "Agent 先起草研究协议（agent-first）" checkbox;
it is enabled only after the external-transfer checkbox is on. Reparse keeps
the original mode.

## 7. Acceptance: original program.md

Input: `C:\Users\Admin\Desktop\program.md` (the original design document).
Transport: real `qwen_work` MCP worker (claim + submit). Project
`prj_db179070071f` is archived after acceptance; job
`impspec_836f0d87eb89`; task `task_70b17ca7f19a`.

| Field | Result |
| --- | --- |
| primary_metric | `quality_score` |
| direction / threshold | `maximize` / `0.5` absolute |
| metrics | 8 (quality_score + 7 weighted components), range 0-100 |
| dataset | 合成 Benchmark; synthetic; size 120; 72/24/24 |
| baseline | Greedy Baseline; script |
| evaluator | `command.custom`; `python evaluator/evaluate.py` |
| budget | 12 experiments; 1 hour; 180 s per experiment; 2 branches |
| preparation | 30 minutes; 4 planner runs; 2 experiments |
| harnesses | WorkBuddy, 千问工作, 豆包工作 enabled (capability-gated) |
| validation | 0 errors, 11 warnings, 1 preparation issue; valid=true |
| conflicts | 0 after source-consistency removed the misread values |
| confirmation | CONFIRMED; project DESIGNING; 12 documents |

The deterministic misreads (`m_0`, `minimize`, default metrics) are recorded
as dropped consistency items in `parsed.consistency`; they are not silently
deleted from the audit trail.

## 8. Limitations

- Agent-first is not an auto-trigger: a verified worker must claim the task.
  The acceptance above used the qwen_work MCP worker; a separate desktop
  client round-trip still requires that client to claim its own task.
- Source consistency is heuristic. It rejects unsupported explicit values and
  requires review for unsupported inferred values; it cannot prove that a
  quote is semantically sufficient.
- The metrics superset rule only applies when names are a superset and
  weights match; otherwise the user must resolve the conflict.
- Agent output is still `INFERRED`, never `EXPLICIT`. A high-confidence
  grounded value is allowed by the gate, but it is labelled in provenance.
- No generic code execution or LLM-judge channel was added. Dataset generator,
  baseline implementation and evaluator implementation remain preparation
  tasks.
- The sanitizer still blocks documents with probable secrets; that is
  intentional.

## 9. Tests

`tests/test_agent_first_import.py` covers:

- original-document source consistency (drops `m_0` / `minimize`);
- scientific conflict is a hard error and a user decision resolves it;
- agent-first requires separate external-transfer authorization;
- real broker round-trip with the original `program.md`, correct scientific
  fields, 0 validation errors, 0 conflicts, and confirmation;
- deterministic original document is blocked by the scientific gate.

Last run: 55 tests passed; frontend `npm run build` passed (Vite chunk-size
warning only).

> Orchestration on top of this import path (one call to review/freeze/preflight/
> start) is documented in `QUICKSTART.md`.