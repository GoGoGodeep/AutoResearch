# Architecture

## 1. Design goals

1. **Durable control, not a chat wrapper.** Research state lives in SQLite; a separate
   worker advances projects even when the browser is closed.
2. **Trusted evaluation.** Candidates are data-only artifacts. The evaluator is code
   outside the candidate's reach; holdout is read once by the finalizer.
3. **Explicit capability status.** A harness that is installed is not the same as a
   harness that can be driven automatically. The UI distinguishes bridge-online,
   client-running, and externally-triggered.
4. **Local-first privacy.** No research data leaves the machine unless the user
   explicitly configures an authorized harness and approves the data flow.
5. **Small operable surface.** Modular monolith + one worker. No Kubernetes, Redis or
   microservice cluster on a single workstation.

## 2. Runtime topology

```text
┌────────────────────────────┐        ┌──────────────────────────────┐
│ React SPA (web/dist)       │        │ FastAPI control plane        │
│ SSE / fetch, cookie auth   │◄──────►│ auth, CSRF, projects, events │
└────────────────────────────┘        │ harness/task/admin APIs      │
                                      └──────────────┬───────────────┘
                                                     │ SQLite WAL
                                      ┌──────────────▼───────────────┐
                                      │ SQLite + artifact store      │
                                      │ runs/auto_research.db        │
                                      │ runs/artifacts/<sha256>      │
                                      └──────────────┬───────────────┘
                                                     │
┌────────────────────────────┐        ┌──────────────▼───────────────┐
│ Desktop harnesses          │        │ Research worker (process)    │
│ WorkBuddy / 千问工作 / 豆包 │◄──────►│ engine, budget, scheduler    │
│ MCP pull / file / manual   │        │ trusted evaluator subprocess │
└────────────────────────────┘        │ git snapshots, monitor       │
                                      └──────────────────────────────┘
```

- **API process** (`auto_research.cli serve`) serves the SPA and REST/SSE. It never
  starts research loops or evaluates candidates.
- **Worker process** (`auto_research.worker_main`) owns project advancement. An OS
  advisory lock (`runs/worker.lock`) guarantees one worker per data directory.
- **Evaluator subprocess** (`auto_research.experiments.runner`) is spawned per run with
  a minimal environment, a timeout, and no worker credentials.

## 3. Module map

| Path | Responsibility |
| --- | --- |
| `core`/`research/engine.py` | durable loop, baseline, experiment cycle, finalization |
| `state.py` | project/task transition tables and validation |
| `budget.py` | reservations, hard counters, observed usage |
| `evaluation/rule_router.py` | deterministic dataset, fixed evaluator, bootstrap |
| `experiments/runner.py` | trusted evaluation entrypoint (holdout guard) |
| `experiments/gitops.py` | baseline commit, candidate branch commit, diffs |
| `harness/discovery.py` | installation/version/process/capability registry |
| `bridge/service.py` | task envelope, handoff files, leases, idempotent result import |
| `bridge/mcp_tools.py` | 11 MCP tool implementations and JSON-RPC dispatch |
| `bridge/mcp_stdio.py` | official MCP SDK stdio server |
| `bridge/http_bridge.py` | authenticated Streamable-HTTP-style JSON-RPC endpoint |
| `api/routes_builder.py` | draft wizard, planner, import, protocol freeze, documents, preflight |
| `api/*` | auth, projects, experiments, harnesses, resources, SSE, artifacts |
| `research/schema.py` | research definition / protocol / resource plan schema and validation |
| `research/types.py` | six research types and dynamic form profiles |
| `research/evaluators.py` | metric computation, weighted score, Pareto front, evaluator self-test |
| `research/planner.py` | Harness Broker planner and labelled deterministic template planner |
| `research/importer.py` | legacy program.md / research.yaml / evaluation_spec.yaml / manifest parsing |
| `research/spec_import/` | Intelligent Import V3: Markdown AST, deterministic extraction, provenance, merge/conflict, semantic validation, missing-field resolution, Harness semantic parsing, state machine and review service |
| `api/routes_import.py` | stateful spec-import API (create/progress/field decisions/confirm/reparse/export) |
| `research/documents.py` | nine generated artifacts, versioning and DB↔file consistency |
| `research/preflight.py` | dataset/baseline/evaluator/GPU/budget/permission checks and gate |
| `research/preparation.py` | protocol freeze, baseline preparation, READY/BLOCKED transition |
| `research/lifecycle.py` | extended lifecycle metadata and safe stage advancement |
| `security.py` | scrypt passwords, sessions, CSRF, worker tokens, rate limit |
| `resources.py` | psutil + nvidia-smi telemetry, GPU admission |
| `gpu_smoke.py` | PTX vector-add kernel through CUDA driver API, OOM probe |
| `research/reporting.py` | Markdown report from persisted evidence |

## 4. State machines

### Project

```text
Legacy: DRAFT -> VALIDATING -> READY -> BASELINING -> RUNNING
        RUNNING -> PLANNING -> IMPLEMENTING -> EXECUTING -> EVALUATING -> VERIFYING
        -> DECIDING -> RECORDING -> RUNNING -> FINALIZING -> COMPLETED
Builder: DRAFT -> SCOPING -> DESIGNING -> REVIEW_REQUIRED -> PREPARING -> VALIDATING
         -> READY -> BASELINING -> RUNNING -> VERIFYING -> COMPLETED
any non-terminal -> PAUSED / BLOCKED / STOPPED / CANCELLED
```

Import jobs have their own persisted state machine, independent from the project
state so a failed import never destroys an existing project:

```text
UPLOADED -> PARSING -> EXTRACTING -> SEMANTIC_ANALYZING -> MERGING -> VALIDATING
         -> REVIEW_REQUIRED -> CONFIRMED
any non-terminal -> PARTIAL_SUCCESS / BLOCKED / FAILED / CANCELLED
```

The Builder path is persisted in SQLite. `REVIEW_REQUIRED` is the only state in which
`freeze_protocol()` is allowed; freeze stores the canonical protocol hash and an
`evaluator_protocols` snapshot. `preflight_gate()` validates the frozen hash and the
latest `preflight_runs` report before the legacy `start` action may move a Builder
project to `BASELINING`. Legacy projects keep `creation_mode='legacy'` and bypass the
new gate exactly as before.

`set_project_state()` validates transitions; `PAUSING`/`STOPPED` are allowed from
active states as safety overrides. Every transition emits a persisted event.

### Agent task

```text
QUEUED / WAITING_FOR_HARNESS → CLAIMED → RUNNING → COMPLETED / FAILED
                         ↘ CANCELLED          ↘ LEASED_EXPIRED → NEEDS_REVIEW
```

A claim creates a 15-minute lease and a monotonically increasing fencing token.
Result submission requires an active lease; duplicate submission returns the existing
result; stale fencing is rejected; cancelled tasks reject results.

### Experiment run

`queued → running → completed / failed / timeout / interrupted / needs_review`.
On worker restart, `running` rows become `interrupted`, the project returns to
`RUNNING` via reconcile, and an event records the interruption. Unknown external
effects are never blindly replayed.

## 5. Data model

SQLite tables (TEXT ids, JSON payloads where appropriate):

`users, sessions, api_tokens, projects, branches, hypotheses, experiment_plans,
experiment_runs, experiment_results, decisions, findings, literature, harness_workers,
harness_sessions, agent_tasks, task_attempts, leases, usage, budget_reservations,
resource_samples, approvals, checkpoints, artifacts, events, audit_log,
research_memory, chat_messages, project_documents, planner_runs, evaluator_protocols,
preflight_runs, import_jobs, import_spec_jobs, meta`.

Schema version 4 adds `import_spec_jobs` (job state, progress, parsed protocol,
field provenance, conflicts, missing-field resolution, review payload, semantic
result, field decisions, diff, version). Existing projects are not rewritten;
the migration is additive and idempotent.

Key invariants:

- Artifacts are content-addressed under `runs/artifacts/<first2>/<sha256>.<ext>` and
  verified on read.
- Events have a monotonic `seq` used by SSE and reconnect.
- `budget_reservations` are settled when an experiment completes; counters are hard
  constraints (experiments, tasks, wall time), not estimates.
- `findings.status` separates `provisional` from `verified`; only the finalizer can
  create a `verified` finding.

## 6. Research loop

For the deterministic rule-router demo:

1. **Baseline**: evaluate the fixed baseline config on dev; persist per-class metrics,
   confusion matrix, dataset hash, commit and artifacts.
2. **Hypothesis**: a programmatic strategy proposes one explainable mutation
   (`add/adjust/bias`), persists a hypothesis with motivation, falsification criteria
   and evidence refs.
3. **Plan**: control = current best config, treatment = candidate, one independent
   variable, fixed seeds, budget, stop conditions.
4. **Snapshot**: write configs to a Git repo; commit on branch `exp/<id>`; record commit.
5. **Execute**: trusted runner evaluates on dev in a subprocess with a timeout and a
   minimal environment.
6. **Verify**: two additional bootstrap seeds check direction stability.
7. **Decide**: improvement ≥ 0.01, minimum bootstrap `p_improved` ≥ 0.9, constraints
   satisfied and score > current best → `accept_provisional`; otherwise reject with a
   recorded reason. No decision is based on self-reported numbers.
8. **Record**: result, decision, finding, semantic/failure memory, events, artifacts.
9. **Stop**: budget, runtime, no-improvement window (4) or user stop.
10. **Finalize**: freeze best config, evaluate holdout exactly once, compare with the
    holdout baseline, create a verified/provisional finding and a report.

### Statistical treatment

- 1,200 dev samples; 500 holdout samples.
- Paired bootstrap over samples (160–200 rounds, seeds 11/29/47) for macro-F1.
- Reported quantities: improvement, bootstrap quantiles, `p_improved`, seed consistency.
- Single-run small gains are never called significant; the report states limitations.

## 7. Evaluation protection

- `rule_router.py` contains the evaluator and dataset generator; it is trusted code.
- Candidate artifacts are JSON weights/biases. The runner validates the config and
  never imports or executes candidate code.
- The runner refuses `--split holdout` unless `AR_ALLOW_HOLDOUT=1`; only the finalizer
  sets that environment variable. Workers cannot request holdout artifacts.
- The UI/API expose aggregate holdout metrics only, not per-sample diagnostics.
- Evaluator/config/dataset hashes are stored with results.
- If a future code-execution mode is added, it requires a real container/VM boundary;
  until then arbitrary code execution is disabled (documented limitation).

## 8. Versioning and reproducibility

- `runs/workspaces/<project>/repo` is a Git repository with a baseline commit and one
  branch/commit per experiment (the machine bundles Git 2.52; otherwise a SHA-256
  filesystem fallback is used and clearly recorded).
- Each run stores config, commit, seed, command, duration, exit code, logs, metrics and
  artifact hashes.
- `autoresearch reproduce --run <id>` re-executes the recorded config and compares the
  score; holdout reproduction requires an explicit audited flag.

## 9. Harness bridge

Modes (per provider, only if verified):

| Mode | Direction | Current state |
| --- | --- | --- |
| Official Push | broker → official API | blocked (no verified personal-desktop interface) |
| MCP Pull | agent → broker tools | implemented & protocol-tested; client round-trip unverified |
| Scheduled Pull | client scheduler → claim | template only; unverified |
| File Handoff | agent ↔ inbox/outbox | implemented; client file access unverified |
| Manual Handoff | user copies/imports | implemented and usable |
| Mock | tests only | not exposed as a project mode |

MCP tools enforce provider identity from a worker token, task assignment, lease,
fencing token, artifact project ownership, holdout denial and result schema. The stdio
server and HTTP bridge share the same implementation. File handoff uses atomic rename,
size limits, schema validation, duplicate detection and quarantine.

## 10. Budget and resources

- Project budgets: max experiments, agent tasks, runtime hours, additional paid cost,
  optional token limit (not enforceable for opaque external tasks).
- Reservations are transactional and settled; failed/retried attempts count.
- Harness usage records distinguish `reported`, `estimated` and `unknown`.
- GPU: global concurrency 1, admission reserves 1 GiB, telemetry from nvidia-smi.
  No GPU job is launched by the deterministic demo. OOM handling is a supervised probe.

## 11. Security and operations

- scrypt passwords, server-side sessions, CSRF header, Origin/Host checks, rate limits.
- Admin and viewer roles; worker tokens are separate and provider-scoped.
- No arbitrary shell/file-read endpoints; artifact reads are hash-verified and bounded.
- LAN binding is explicit; the app prints real interface URLs and never edits firewall
  or router rules. HTTPS is provided via a reverse proxy, documented separately.
- Backup via `scripts/backup_db.py` (SQLite online backup + integrity check).

## 12. Known architectural gaps

1. No verified external trigger for the three desktop harnesses; manual/file modes are
   the honest fallback.
2. No container/VM sandbox (Docker and WSL are not installed), so arbitrary candidate
   code execution is disabled.
3. Token accounting for opaque desktop clients is unknown unless they report usage.
4. Cross-device LAN acceptance requires a second authorized device.
5. The prompt-optimization demo is intentionally blocked until a harness and protected
   model evaluator exist; no synthetic model outputs are generated.

See `docs/decisions/` for the rationale behind these trade-offs.