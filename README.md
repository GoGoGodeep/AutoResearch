<p align="center">
  <img src="web/public/favicon.svg" width="96" height="96" alt="Auto Research Lab icon">
</p>

**English** | [简体中文](README.zh-CN.md)

# Auto Research Lab

Local-first research control plane for a single RTX 5060 Ti workstation. It runs a
durable, deterministic research loop, protects evaluation and holdout data, records
every experiment with evidence, and exposes a real LAN-ready web console plus a CLI.

> **Status is explicit, not aspirational.** The deterministic CPU demo is verified
> end-to-end. The three desktop harnesses are detected and their bridge/config paths
> are implemented. All three MCP pull round-trips are verified (nonce-matched), and
> QwenWork file handoff is verified. **No desktop agent auto-trigger has been verified
> yet**; the UI marks auto-trigger as `unverified` and never pretends a task is running.

---

## What is verified on this machine

| Area | Evidence | Status |
| --- | --- | --- |
| Environment | Windows 11 26200, i5-14490F, 15.8 GB RAM, RTX 5060 Ti 8 GB, driver 610.88 | verified |
| GPU kernel | PTX `vector_add` executed through the CUDA driver API, result verified | PASS |
| Research loop | 12 measured experiments → dev 0.3988→0.8308 → one holdout run 0.8162 | PASS |
| Reproducibility | `autoresearch reproduce --run <run_id>` matched the stored score (0.8280) in the validation DB | PASS |
| Durable recovery | interrupted run marked `interrupted`, project reconciled to RUNNING | PASS |
| API/UI | React console built; Playwright walkthrough of dashboard/project/graph/agents/resources | PASS |
| Tests | `22 passed` (`pytest -q`) | PASS |
| Harness installation | WorkBuddy 5.12.3, 千问办公 2.4.4, 豆包工作 2.38.25 installed & running | verified |
| Harness round-trip | All three MCP pull: nonce-matched; QwenWork file handoff: nonce-matched | PASS |

See [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) for commands, exit codes and the full
acceptance matrix, and [`docs/HARNESS_CAPABILITIES.md`](docs/HARNESS_CAPABILITIES.md)
for the machine-observed harness registry.

---

## Quickstart

```powershell
cd "D:\Auto Research\auto-research"

# 1. Diagnose environment (DB, GPU, git, web build, harnesses)
.\.venv\Scripts\python.exe -m auto_research.cli doctor

# 2. Start API + research worker
.\start.ps1

# 3. Open http://127.0.0.1:8080 and create the first administrator
```

The first-run setup endpoint only works while zero users exist. Passwords are hashed
with scrypt; sessions are HttpOnly cookies; mutating requests require a CSRF header.

### Run the verified demo

Open **项目 → 确定性规则路由器 → 开始**. The worker measures a baseline,
runs a deterministic coordinate search, records every decision, freezes the best
configuration, performs one holdout evaluation, and generates a report.

Reference run on this workstation (max 12 experiments):

| Quantity | Value |
| --- | --- |
| Baseline dev macro-F1 | 0.3988 |
| Best dev macro-F1 | 0.8308 |
| Holdout candidate macro-F1 | 0.8162 |
| Holdout baseline macro-F1 | 0.4184 |
| Holdout verified | yes (Δ +0.4378) |
| Wall time | ~20 s |

These numbers describe the synthetic dataset and fixed evaluator only — not any model.

---

## Screenshots

| View | Preview |
| --- | --- |
| Overview | `docs/screenshots/02-overview.png` |
| Project workspace | `docs/screenshots/03-project.png` |
| Research graph | `docs/screenshots/05-graph.png` |
| Report | `docs/screenshots/06-report.png` |
| Agent Center | `docs/screenshots/07-agents.png` |
| Resources | `docs/screenshots/08-resources.png` |
| Mobile | `docs/screenshots/09-mobile.png` |

Screenshots were captured from a validation database with a completed demo; the shipped
production database starts with the demo in READY so the user can run it themselves.

## Architecture (short)

```text
Browser (LAN) ──► FastAPI control plane ──► SQLite WAL + artifact store
                        │
                        ├── durable research worker (separate process)
                        │      ├── deterministic engine / budget / state machine
                        │      ├── trusted evaluator (subprocess, data-only candidates)
                        │      └── git snapshots + content-addressed evidence
                        │
                        └── harness bridge
                               ├── stdio MCP server (official SDK)
                               ├── authenticated HTTP JSON-RPC bridge
                               ├── file handoff inbox/outbox
                               └── manual import (transparent fallback)
```

- The API and worker are separate processes; closing the browser does not stop research.
- One worker owns a data directory via an OS file lock; duplicate workers exit.
- **Evaluator ≠ candidate**: candidates are JSON data, never imported as code.
- Holdout labels are only read by the trusted finalizer; workers and UI never receive
  per-sample holdout data.
- Every control action is CSRF-protected and audited; worker tokens are scoped to one
  provider and cannot act as an administrator.

Full detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Three desktop harnesses

| Product | Detected | Bridge paths implemented | Auto-trigger |
| --- | --- | --- | --- |
| WorkBuddy 5.12.3 | running, CodeBuddy CLI present | MCP pull, file handoff, manual | **unverified** |
| 千问工作 2.4.4 | running | MCP pull, file handoff, manual | **unverified** |
| 豆包工作 2.38.25 | running | MCP pull, file handoff, manual | **unverified** |

QwenWork MCP pull (`task_7b7e9cc9e06e`), WorkBuddy MCP pull (`task_0081bc855de3`) and
Doubao MCP pull (`task_2c4b8e2c1300`) are verified with matching nonces; QwenWork file
handoff (`task_333725ac03ae`) is verified. Auto-trigger remains unverified for all three.

The bridge exposes 11 MCP tools (`claim_task`, `submit_result`, `read_artifact`,
`heartbeat`, `request_experiment`, …) with leases, fencing tokens and idempotent
submission. The lab **does not** call private client APIs, read auth tokens, click
security dialogs, or bypass vendor limits.

To verify one provider:

```powershell
autoresearch token create --name workbuddy --provider workbuddy
autoresearch harness test --provider workbuddy --mode manual
```

Give the generated task/prompt to the desktop agent and import the returned JSON in
**Agent Center**. A PASS requires the returned `structured_result.nonce` to match.
Until a provider has a verified round-trip, the Agent Center keeps `external trigger: unverified`.

Per-provider guides:

- [`integrations/workbuddy/README.md`](integrations/workbuddy/README.md)
- [`integrations/qwen_work/README.md`](integrations/qwen_work/README.md)
- [`integrations/doubao_work/README.md`](integrations/doubao_work/README.md)

---

## Web console

- **Research Project Builder** — four-step wizard (definition → protocol → resources →
  preflight), AI-assisted / expert / import modes, dynamic evaluator and metric editor,
  draft resume, protocol freeze, nine generated research artifacts, and a real preflight
  gate before any formal run.
- **Intelligent Markdown import (V3)** — upload-first flow; Markdown AST parsing,
  deterministic field extraction, optional verified-Harness semantic analysis,
  per-field provenance with source line ranges, conflict review, preparation tasks,
  and a persisted import state machine (`import_spec_jobs`). See
  `docs/SPEC_IMPORT_V3.md`.
- **Overview** — project portfolio, real optimization trajectory, compute, harnesses,
  findings, pipeline state.
- **Project workspace** — overview, hypotheses, experiments, research graph, memory,
  artifacts, report, settings; start/pause/resume/stop; budget approvals.
- **Experiments** — searchable ledger; per-experiment diff, run metadata, evidence,
  decision reason, reproduction.
- **Research graph** — goal → hypothesis → experiment → finding (React Flow), focused
  on the latest experiments for readability.
- **Agent Center** — three harness cards, capability matrix, real test tasks, task
  queue, manual result import, bridge status.
- **Resources** — CPU/RAM/GPU telemetry, CUDA smoke test, supervised OOM probe.
- **Settings** — account, worker tokens, approvals, audit log, host facts.

The **Research Chat** panel is a read-only structured query over the SQLite database.
It does not call a model and cannot execute commands; action requests go through the
normal approval/budget path.

---

## CLI

```text
autoresearch init
autoresearch serve [--host 127.0.0.1] [--port 8080] [--lan] [--no-worker]
autoresearch run --project <id|name>
autoresearch status | pause | resume | stop
autoresearch experiments --project <id> | compare <exp_a> <exp_b>
autoresearch budget --project <id>
autoresearch report --project <id>
autoresearch reproduce --run <run_id> [--allow-holdout]
autoresearch doctor [--gpu-test/--no-gpu-test] [--strict]
autoresearch harness discover | registry | test --provider <p> --mode manual
autoresearch token create --name <n> --provider <p>
```

CLI and Web share the same control/storage layer; the CLI never creates a second
research engine.

### LAN mode

```powershell
.\start.ps1 -Lan -Port 8080
# or
.\.venv\Scripts\python.exe -m auto_research.cli serve --lan --port 8080
```

This binds `0.0.0.0`, computes the local /24, and keeps authentication enabled.
It does **not** change the firewall, router or public exposure. See
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md). Cross-device verification requires a
second authorized device; this workstation only verified local-interface access.

---

## Data layout

```text
auto-research/
  src/auto_research/       # API, worker, engine, evaluator, bridge, security
  web/                     # React + TypeScript + Vite + ECharts + React Flow
  integrations/            # worker prompts, MCP configs, per-provider guides
  projects/example_cpu/    # runnable deterministic demo
  projects/example_prompt/ # blocked prompt demo (requires verified harness)
  runs/                    # runtime data (gitignored)
    auto_research.db       # SQLite WAL
    artifacts/             # content-addressed evidence
    workspaces/            # git snapshots per project
    bridge/                # inbox/outbox/archive/quarantine
    reports/  backups/  logs/
  docs/                    # architecture, deployment, security, tests, decisions
```

`runs/` is never committed. Back up with:

```powershell
.\.venv\Scripts\python.exe scripts\backup_db.py
```

Artifacts are immutable and hash-verified. The system does not automatically delete
the best solution or evidence.

---

## Security posture

- First-run admin, scrypt password hashing, HttpOnly SameSite session cookie.
- CSRF header on every mutating control request; Origin/Host validation.
- Login rate limiting; admin/viewer roles; provider-scoped worker tokens.
- Strict path normalization; artifact hash verification; upload size limits.
- No shell endpoint; no arbitrary candidate code execution; no Docker socket.
- Holdout is evaluated once by the trusted finalizer; worker tools deny holdout
  artifacts; the UI never exposes per-sample holdout diagnostics.
- LAN access is authenticated; HTTPS is recommended for long-term LAN use (reverse
  proxy configuration is documented, not auto-applied).

Known limitations are listed in [`docs/SECURITY.md`](docs/SECURITY.md) and
[`docs/TEST_REPORT.md`](docs/TEST_REPORT.md).

---

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
cd web; npm.cmd run build
```

Latest result: **22 passed**; production frontend build succeeded. The test report
separates mock/unit tests from real hardware and real harness tests. Only nonce-verified
round-trips are claimed as PASS.

---

## Documentation

- [`SPEC.md`](SPEC.md) — original product specification
- [`AGENTS.md`](AGENTS.md) — engineering rules for future contributors
- [`docs/USAGE_zh.md`](docs/USAGE_zh.md) — 中文使用指南
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md)
- [`docs/HARNESS_CAPABILITIES.md`](docs/HARNESS_CAPABILITIES.md)
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)
- [`docs/SECURITY.md`](docs/SECURITY.md)
- [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md)
- [`docs/decisions/`](docs/decisions/)





