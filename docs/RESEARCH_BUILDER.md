# Research Project Builder V2

This document describes the incremental Research Project Creation V2 upgrade. It
complements `SPEC.md` and `ARCHITECTURE.md`; it does not replace the original
research engine or its evidence rules.

## 1. What changed

- A new four-step **builder wizard** replaces the old single project modal:
  Research Definition → Research Protocol → Resource Budget → Review & Preflight.
- Three creation modes: **AI-assisted**, **Expert**, **Import**. All modes write the
  same canonical protocol and pass the same preflight.
- Six research types with dynamic defaults: algorithm optimization, prompt/agent
  optimization, exploratory research, paper reproduction, model optimization, custom.
- A **Research Planner** with two explicit paths:
  - `harness`: creates a real task through the existing Harness Broker and accepts
    only a real worker result that passes schema validation;
  - `deterministic`: a local rule-based template plan labelled
    `deterministic_template`. It never presents itself as model output and never
    invents literature, measurements or capabilities.
- A dynamic evaluation framework: multiple metrics, weighted composite, Pareto
  objectives, built-in rule-router/classification/evidence evaluators, and a
  permission-gated custom command evaluator contract. LLM judge / human / hybrid are
  declared but blocked until their channel is verified.
- A **Research Preparation** stage that writes nine artifacts, measures the built-in
  baseline for real, runs the evaluator self-test, and persists a preflight report.
- A strict **Preflight Gate** before the legacy research engine may start a Builder
  project.
- New persisted states: `SCOPING`, `DESIGNING`, `REVIEW_REQUIRED`, `PREPARING`,
  `VALIDATING`, `CANCELLED`. Legacy states are preserved.

## 2. Data model (schema v3)

New columns on `projects`:

| Column | Meaning |
| --- | --- |
| `research_type` | one of the six types |
| `creation_mode` | `ai`, `expert`, `import`, or `legacy` |
| `protocol_json` | canonical definition + research protocol |
| `resources_json` | budget, harness routing, execution profile |
| `preflight_json` | latest preflight report |
| `builder_json` | wizard progress and planner interactions |
| `protocol_version` | frozen protocol version (0 = draft) |
| `protocol_frozen_at` / `protocol_hash` | freeze evidence |
| `workspace_ref` | research workspace |

New tables:

- `project_documents` — versioned research artifacts; unique `(project_id, doc_type, version)`.
- `planner_runs` — planner requests, plans, validation, task id and state.
- `evaluator_protocols` — frozen evaluator/protocol snapshots by version.
- `preflight_runs` — every preflight execution and report.
- `import_jobs` — import source, SHA-256, parsed summary, conflicts.

Existing tables and rows are not rewritten except for additive columns. The backup
created before migration is listed in the test report.

## 3. Lifecycle

```text
DRAFT -> SCOPING -> DESIGNING -> REVIEW_REQUIRED -> PREPARING -> VALIDATING
      -> READY -> BASELINING -> RUNNING -> VERIFYING -> COMPLETED
```

- `REVIEW_REQUIRED` is the only state where `freeze_protocol()` is accepted.
- Freeze stores a canonical hash that excludes volatile provenance timestamps.
- `preflight_gate()` requires a frozen hash that still matches and a passing preflight
  report no older than 72 hours.
- A failed preflight ends in `BLOCKED`, with the protocol and documents preserved.
- Legacy projects (`creation_mode='legacy'`) keep their original start path.

## 4. API surface

Read-only:

```text
GET  /api/research/templates
GET  /api/research/schema?type=...
GET  /api/research/capabilities
GET  /api/builder/{pid}
GET  /api/builder/{pid}/planner
GET  /api/builder/{pid}/planner/{run_id}
GET  /api/projects/{pid}/protocol
GET  /api/projects/{pid}/documents
GET  /api/projects/{pid}/documents/detail?doc_type=...
```

Admin + CSRF:

```text
POST  /api/builder/drafts
PATCH /api/builder/{pid}
POST  /api/builder/{pid}/validate
POST  /api/builder/{pid}/review
POST  /api/builder/{pid}/planner
POST  /api/builder/{pid}/planner/{run_id}/apply
POST  /api/builder/{pid}/import/preview
POST  /api/builder/{pid}/import/apply
POST  /api/builder/{pid}/preflight
POST  /api/builder/{pid}/finalize
POST  /api/projects/{pid}/preflight
PUT   /api/projects/{pid}/documents
POST  /api/projects/{pid}/actions/cancel
```

## 5. Generated artifacts

| Artifact | Source of truth |
| --- | --- |
| `research.yaml` | canonical protocol + resources |
| `program.md` | protocol narrative; import-compatible sections |
| `research_plan.md` | planner provenance, routes, assumptions |
| `evaluation_spec.yaml` | evaluation block + metrics + protocol hash |
| `dataset_manifest.json` | dataset + SHA-256 + protocol hash |
| `baseline_spec.md` | baseline contract + prepared measurements |
| `resource_budget.yaml` | resource plan |
| `research_risks.md` | declared risks, assumptions, uncertainties |
| `preflight_report.json` | latest real preflight report |

Structured documents are two-way: saving an edited `research.yaml`,
`evaluation_spec.yaml`, `dataset_manifest.json` or `resource_budget.yaml` parses the
content in the transaction, updates `protocol_json` / `resources_json`, then regenerates
all canonical artifacts. Every save creates a new version; old versions remain. After
freeze, documents are read-only.

## 6. Evaluation framework

A metric specification contains name, description, range, unit, direction, primary /
secondary role, weight, minimum improvement, absolute/relative improvement, hard
constraint, constraint operator/value, and statistical method.

Supported execution:

- `builtin.rule_router` — deterministic data + fixed evaluator + bootstrap.
- `builtin.classification` — metrics from `labels.jsonl` + `predictions.jsonl`.
- `builtin.evidence_check` — evidence traceability coverage for exploratory research.
- `command.custom` — runs only when `allow_command_execution` is explicitly granted;
  reads `AR_LABELS`, `AR_PREDICTIONS`, writes `AR_OUT`. Preflight executes a fixture and
  validates that every declared metric exists.

Declared but blocked until verified: `llm_judge`, `human`, `hybrid`. The platform does
not fabricate judge or human scores.

## 7. Current limitations

1. **Automatic execution is limited to the built-in rule-router protocol.** Custom
   evaluator projects can be designed, validated, frozen and prepared, but the existing
   research engine cannot generate domain candidates for them. Starting such a project
   returns a clear 409 instead of pretending to run. A harness execution adapter for
   generic evaluators is future work.
2. **Prompt/Agent optimization cannot pass preflight without a verified review
   channel.** The protocol and UI are complete, but LLM judge/human review is not yet
   verified, so the project is blocked with reasons.
3. **Exploratory research can be prepared but not auto-run.** Its evidence checker is
   real, but the search loop requires a verified harness adapter.
4. **Holdout finalization is implemented only for the built-in rule router.** Other
   evaluators record a holdout policy in the protocol; a generic trusted finalizer is
   not yet implemented.
5. **Preparation runs in a bounded API thread.** It is one-shot and writes trusted
   evaluator subprocesses, not a research loop. Moving it to the worker queue is a
   hardening item.
6. **PDF/paper import is not parsed.** Text/Markdown/YAML/JSON and repository paths are
   supported; binary papers are rejected rather than silently ignored.
7. **GPU protocols** are admitted only against live telemetry; model optimization
   requires at least 512 MiB and single-GPU serial execution. Full training was not run.
8. **LAN acceptance** was exercised over `0.0.0.0` on the host, not from a second
   physical device.
## 8. V3 addendum: Intelligent Research Spec Import

Import mode is now a first-class pipeline, described in `SPEC_IMPORT_V3.md`.

- Upload Markdown first; name/type/question are extracted, not pre-filled by the user.
- Markdown AST (markdown-it-py) -> deterministic fields -> optional verified Harness
  semantic analysis -> merge -> schema + semantic validation -> field review.
- Every field has provenance (file, section, line range, method, source type,
  confidence, review flag). 109 registry fields are reviewed; only problems are shown
  by default.
- Structured files (`research.yaml`, `evaluation_spec.yaml`, `dataset_manifest.json`,
  `resource_budget.yaml`) merge with a fixed priority; disagreements become conflicts.
- Missing resources become preparation tasks instead of blocking the draft.
- Confirmed fields stay locked on re-import; the diff shows proposed changes with
  `locked: true`.
- Import state is persisted separately in `import_spec_jobs`
  (`UPLOADED...REVIEW_REQUIRED/CONFIRMED`, plus `PARTIAL_SUCCESS/BLOCKED/FAILED/CANCELLED`).
- Source Markdown is preserved as `source/<filename>`; `import_report.json` and
  `field_provenance.json` are written on confirm.
