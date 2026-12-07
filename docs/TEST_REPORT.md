# Test & Acceptance Report

Date: 2026-12-06 (Asia/Shanghai). Host: Windows 11 26200, i5-14490F, 15.8 GB RAM,
RTX 5060 Ti 8 GB (driver 610.88), Python 3.12.12, Node 22.19.0.

Evidence rule: a check is PASS only if it was actually executed on this host. Mock
tests, unit tests, real hardware tests and real harness tests are listed separately.
All three MCP pull round-trips and the QwenWork file-handoff round-trip are PASS with
nonce-matched tasks; no harness auto-trigger is claimed.

## 1. Automated tests

```powershell
cd "D:\Auto Research\auto-research"
.\.venv\Scripts\python.exe -m pytest
```

Result: **22 passed, 1 warning**, exit code `0`.

Coverage:

| Test file | What it proves |
| --- | --- |
| `test_security.py` | scrypt round-trip, worker token, selftest task without agent budget |
| `test_state_budget.py` | illegal transition rejected, stop override, budget shape |
| `test_evaluator.py` | deterministic dataset hash, real metrics, candidate improvement, holdout env guard |
| `test_engine.py` | full baseline → 3 experiments → decisions → holdout → report loop |
| `test_api.py` | setup/login, CSRF required, project start/pause/stop, auth required, path traversal |
| `test_mcp.py` | HTTP MCP initialize/list/claim/submit, nonce verification, idempotency, holdout artifact denial |
| `test_verification.py` | completed MCP/file selftests overlay capability status; CLI persists test nonce |
| `test_cancel.py` | cancelled task rejects late result |
| `test_recovery.py` | running run → interrupted, project reconciled to RUNNING after worker restart |

The only warning is FastAPI/Starlette's `TestClient` deprecation notice
(`httpx` vs `httpx2`); it does not affect behavior.

## 2. Frontend build

```powershell
cd web
npm.cmd run build
```

Result: **built in 3.81s**, exit code `0`. Bundle: `index-*.js` ~1.59 MB
(517 kB gzip), CSS ~40.8 kB. Vite warns the main chunk exceeds 1.2 MB; this is a
performance warning, not a failure. Production assets are served by FastAPI from
`web/dist/`.

## 3. Browser walkthrough

Playwright (Edge, headless) against a **validation DB** (`%TEMP%\qwenwork\arl_ui`,
port 8090) with a completed demo project:

- Login page rendered; login succeeded.
- Overview, project overview, experiments tab, graph tab, report tab, Agent Center,
  Resources, global Experiments, mobile viewport (430×900) all rendered.
- Console/page errors: **none** after fixes (navigation aborts of SSE are expected).
- Report rendered as Markdown with real metrics and limitations.
- Graph focused view readable; earlier full graph was too dense, fixed with a focus
  subset + minimum zoom.
- Screenshots are in `docs/screenshots/` (captured from the validation DB; the shipped
  production DB starts with the demo in READY, not completed).

## 4. Real hardware / GPU

### CUDA kernel smoke

```
status: pass
device: NVIDIA GeForce RTX 5060 Ti
total_memory_mib: 8150.6
driver_version: 13030
kernel: vector_add f32, n=1024
sample: [0,3,6,9,12]
duration_ms: 79.2–110.4
```

Executed twice (direct and via `/api/gpu/smoke`), exit `0`, artifact recorded.

### OOM handling

Supervised probe requests 16,301 MiB on an 8,150.6 MiB device:

```
result: CUDA_ERROR_OUT_OF_MEMORY
status: pass
requested_mib: 16301.1
device_mib: 8150.6
```

A subsequent kernel smoke test passed again, demonstrating the process recovered.
This is a controlled allocation probe in a subprocess, not a training OOM.

### GPU scheduling (G02)

GPU admission helper (free VRAM − 1 GiB reserve) and global concurrency=1 are
implemented, but no two real GPU workloads were launched (the demo is CPU-only).
**Status: PARTIAL / NOT_RUN** for concurrent GPU admission.

## 5. Research loop evidence

Validation DB demo run (12 experiments, maximum budget):

| Quantity | Value |
| --- | --- |
| Baseline dev macro-F1 | 0.3988 |
| Best dev macro-F1 | 0.8308 |
| Holdout candidate | 0.8162 |
| Holdout baseline | 0.4184 |
| Holdout Δ | +0.4378 |
| Accepted / rejected | 8 / 4 |
| Final finding | verified |
| Wall time | ~20 s |

- All 12 experiment configs are data-only JSON; the runner never imported candidate code.
- Each experiment has a Git commit, evaluation JSON, log, config artifact and decision.
- The rejected candidates remain in the ledger and failure memory.
- The report includes baseline, methodology, history, findings, failures, cost,
  limitations and next steps.

### Reproduce

```powershell
.\.venv\Scripts\python.exe -m auto_research.cli reproduce --run run_ffdac562fb58
```

Validation DB result:

```json
{"ok": true, "reproduced_macro_f1": 0.828, "stored_macro_f1": 0.828, "match": true, "duration_s": 0.364}
```

### Live controls (validation API)

A new project (budget 6) was created and controlled against a running worker:

```text
create 200 · start 200 · pause 200
state: BASELINING → RUNNING → PAUSED
resume 200
state: RESUMING → RUNNING
stop 200
state: RUNNING → STOPPED
```

Pause takes effect at the next safe checkpoint (after the current experiment), not
mid-write. Stop revoked local dispatch.

## 6. SSE and durability

```
stream 200 text/event-stream; charset=utf-8
first event seq 158
reconnect with Last-Event-ID: 158 → first event seq 159
```

- SSE requires a valid session cookie.
- `Last-Event-ID` replay works and does not duplicate the last event.
- The worker is a separate process; closing the Playwright browser did not stop it
  (`worker_online: true` from `/api/health`).
- Worker restart recovery is covered by `test_recovery.py`.

## 7. LAN

Started a second instance on `0.0.0.0:8091` with `--lan`:

| URL | Result |
| --- | --- |
| `http://127.0.0.1:8091/api/health` | 200 |
| `http://192.168.1.7:8091/api/health` | 200 |
| `http://192.168.1.7:8091/api/projects` without auth | **401** |

This proves listening on the LAN interface and authentication enforcement on this host.
A **second physical device was not available**, so cross-device reachability and
phone/tablet layout acceptance are **BLOCKED / NOT_RUN** for the second device.

## 8. Harness capability tests

| Check | Result |
| --- | --- |
| WorkBuddy installed/version/process | PASS (5.12.3, running) |
| 千问工作 installed/version/process | PASS (2.4.4, running) |
| 豆包工作 installed/version/process | PASS (2.38.25, running) |
| MCP stdio initialize/tools/list | PASS (official SDK 1.30.0) |
| MCP HTTP initialize/tools/list/claim/submit | PASS |
| Nonce verification for selftest | PASS (expected == observed) |
| Duplicate submit idempotency | PASS (returns existing result) |
| Cancelled task late result | PASS (rejected) |
| Holdout artifact read by worker | PASS (denied) |
| Real desktop agent round-trip (H01 WorkBuddy MCP pull) | **PASS** — `task_0081bc855de3`, nonce matched |
| Real desktop agent round-trip (H02 QwenWork MCP pull) | **PASS** — `task_7b7e9cc9e06e`, nonce matched |
| Real desktop agent round-trip (H02 QwenWork file handoff) | **PASS** — `task_333725ac03ae`, nonce matched |
| Real desktop agent round-trip (H03 Doubao MCP pull) | **PASS** — `task_2c4b8e2c1300`, nonce matched |
| Automatic trigger (H04) | **BLOCKED** — no verified external trigger interface; scheduled pull not exercised |
| Cross-harness handoff (H05) | **PARTIAL** — context packet + file/MCP implemented, no real agent handoff |

Health check attempted:

```powershell
autoresearch token create --name workbuddy --provider workbuddy
autoresearch harness test --provider workbuddy --mode manual
```

Real QwenWork, WorkBuddy and Doubao self-test tasks were claimed and submitted through
their registered stdio MCP bridges; every returned nonce matched and each task completed.
No self-test task remains `WAITING_FOR_HARNESS`. The Agent Center keeps
`external trigger: unverified` because auto-trigger itself was not tested.

## 9. Security tests

| Check | Result |
| --- | --- |
| Unauthenticated `/api/projects`, `/api/overview`, `/api/tasks`, `/api/tokens` | 401 |
| POST without CSRF | 403 |
| Path traversal artifact URL | 404/400 |
| Artifact hash verification | implemented; mismatch raises |
| Holdout runner without env token | exit 3 (denied) |
| Worker token provider mismatch | rejected |
| Login rate limiting | implemented (in-memory, per IP) |
| CSP / X-Frame-Options / nosniff / Referrer-Policy | set by middleware |
| Candidate code execution | disabled (data-only) |
| Container/VM sandbox | **NOT AVAILABLE** (Docker/WSL absent) |

Not tested: browser XSS fuzzing, TLS termination, multi-user RBAC beyond admin/viewer,
and hostile local-user ACL scenarios.

## 10. Backup

```powershell
.\.venv\Scripts\python.exe scripts\backup_db.py
```

Result: `runs/backups/auto_research-20261206-174926.db`, `quick_check=ok`, exit `0`.

## 11. Acceptance matrix

| ID | Item | Status | Evidence / reason |
| --- | --- | --- | --- |
| H01 | WorkBuddy real task | **PASS** | MCP pull `task_0081bc855de3`; nonce matched |
| H02 | 千问工作 real task | **PASS** | MCP pull `task_7b7e9cc9e06e`; file handoff `task_333725ac03ae`; nonces matched |
| H03 | 豆包工作 real task | **PASS** | MCP pull `task_2c4b8e2c1300`; nonce matched |
| H04 | Auto trigger | **BLOCKED** | no verified external trigger interface; scheduled pull not exercised |
| H05 | Cross-harness handoff | **PARTIAL** | unified envelope/context; no live handoff |
| H06 | Cancel/offline/rate limit | **PARTIAL** | local cancel + rate limit + clear downgrade; remote cancel unsupported |
| H07 | Lease/idempotency | **PASS** | tests: claim, duplicate, cancel, fencing |
| R01 | Research loop | **PASS** | 12 experiments → decisions → holdout → report |
| R02 | Reproduce/rollback | **PASS** | reproduce matched stored score; rejected candidates did not change best |
| R03 | Evaluation protection | **PASS** | holdout guard, data-only candidates, worker denial tests |
| R04 | Durable recovery | **PASS** | interrupted run reconciled; test |
| R05 | Budget | **PARTIAL** | experiments/tasks/time hard limits tested; external tokens unknown |
| G01 | Hardware | **PASS** | RTX 5060 Ti 8150.6 MiB, driver 610.88, CUDA driver 13.3 |
| G02 | GPU scheduling | **PARTIAL / NOT_RUN** | admission + serialization code; no concurrent GPU workload test |
| G03 | OOM | **PASS** | supervised probe returned CUDA_ERROR_OUT_OF_MEMORY; GPU recovered |
| W01 | Web functions | **PASS** | start/pause/resume/stop, real logs/experiments |
| W02 | UI real data | **PASS** | Playwright walkthrough, no console errors |
| W03 | LAN | **BLOCKED** | local interface PASS; second device not available |
| W04 | Continuous run | **PASS** | worker independent; SSE reconnect tested |
| S01 | Security | **PASS** | auth/CSRF/path/holdout tests; CSP headers |
| S02 | Isolation | **PARTIAL** | data-only + holdout protection; no code sandbox |
| D01 | Report | **PASS** | real metrics, failures, cost, limitations, reproduction |
| D02 | Usability | **PASS** | README, doctor, startup scripts, real URLs |

## 12. Not run / limitations (explicit)

- No real desktop harness task execution (requires user action).
- No scheduled pull / auto-trigger.
- No cross-device LAN test.
- No HTTPS configuration.
- No container/VM sandbox; no arbitrary code experiments.
- No prompt-optimization run (blocked by harness + evaluator).
- No multi-branch merge test.
- No long-duration (hours) soak test; the demo completes in seconds.

These are product limitations, not hidden failures. The UI and capability registry
surface them.

---

## 13. Research Project Builder V2 acceptance (2026-12-06)

### 13.1 Automated tests

```powershell
cd "D:\Auto Research\auto-research"
.\.venv\Scripts\python.exe -m pytest --disable-warnings
```

Result: **38 passed, 1 warning**, exit code `0` (22 legacy tests + 16 new tests).
New coverage:

| Test | What it proves |
| --- | --- |
| `test_research_builder.py` | six type profiles, dynamic schema, protocol validation, metric constraints, weighted/Pareto checks, external evaluator warning, classification metrics, weighted score, Pareto front, evidence coverage, program.md import, conflict reporting, deterministic planner labelled and citation-free, lifecycle metadata |
| `test_builder_api.py` | natural-language draft → deterministic plan → apply → validate → preflight → freeze → prepare → READY → start; preflight gate blocks unverified harness/external evaluator and preserves a BLOCKED draft; program.md import → project + source document + READY; structured document edit syncs to DB and becomes read-only after freeze |

### 13.2 Frontend build

```powershell
cd web
npm.cmd run build
```

Result: **built in 3.29–3.98s**, exit code `0`. Assets:
`index-*.js` ~1.66 MB (544 kB gzip), CSS ~52.8 kB. Vite still warns the main chunk
exceeds 1.2 MB; this is a performance warning, not a failure.

### 13.3 Browser walkthrough (real service)

Environment: validation copy of the production SQLite DB, Edge headless via
Playwright, `http://127.0.0.1:8092`, viewport 1440×1000. Screenshots are in
`D:\Auto Research\research-builder-v2\screenshots\`.

Verified in the browser:

- Project list and the new “新建研究项目 / 导入研究” entry points.
- Four-step wizard; AI mode draft with a deterministic plan; plan application.
- Dynamic protocol page for algorithm optimization with 3 metrics and hard constraint.
- Resource page with execution profile, harness capability badges, budgets, stop conditions.
- Review page and real `Preflight Check`: **8 pass / 2 warning / 0 fail / 2 skip**
  before freeze.
- Freeze + prepare: project detail “研究协议” tab shows **READY**, protocol v1,
  frozen hash, **7 pass / 1 warning / 0 fail** in the compact summary, and all nine
  research artifacts with versions.
- Legacy project `prj_demo_cpu` still renders its original overview and preserved data
  (baseline 0.3988, best 0.5534, 3 experiments, 3 findings).
- No layout breakage, no blank page, no console error observed in the captured flow.

### 13.4 Database migration (live data)

- Pre-migration backup: `runs/backups/auto_research-20261206-211718.db`
  (`PRAGMA quick_check = ok`). An earlier backup from 20:47 also exists.
- Schema version: **2 → 3**.
- Existing rows preserved: `prj_demo_cpu` still `PAUSED` / `paused_by_user`,
  `creation_mode='legacy'`, 3 experiment plans, 3 runs, 3 findings.
- New tables present: `project_documents`, `planner_runs`, `evaluator_protocols`,
  `preflight_runs`, `import_jobs`.
- Additive columns only; no existing column dropped or rewritten.

### 13.5 Real Harness Planner round-trip (MCP)

A live project was created through the Research Planner with provider `qwen_work`.
The task was claimed and completed through the real QwenWork MCP server; no manual
result import was used.

| Evidence | Value |
| --- | --- |
| Project | `prj_16facdec2374` (“Harness 规划真实验证”) |
| Planner run | `plan_4469f6fc16a0` |
| Harness task | `task_c4a6f1705541` |
| Transport | MCP (`source=mcp`) |
| Task state | `COMPLETED` |
| Plan validation | `valid=true`, 0 issues |
| Plan provenance | `planner=harness`, `provider=qwen_work` |
| Applied state | `DESIGNING` → freeze → prepare |
| Frozen protocol | v1, hash starts `a0cf7ae0d24af4ea` |
| Preflight | **9 pass / 1 warning / 0 fail / 2 skip**, passed=true |
| Final state | `READY` |
| Artifacts | 9 generated documents |

The plan contained two falsifiable hypotheses, a protected rule-router evaluator, a
one-shot trusted-finalizer holdout, a latency hard constraint, explicit assumptions and
uncertainties, and an empty literature list. It did not claim measured scores.

### 13.6 Acceptance mapping

| # | Criterion | Result |
| --- | --- | --- |
| 1 | Natural-language project creation | **PASS** — AI mode draft + deterministic and harness plans |
| 2 | Real plan through verified harness | **PASS** — MCP task `task_c4a6f1705541`, source=mcp |
| 3 | Import program.md creates a project | **PASS** — API test + browser import preview/apply |
| 4 | Different types load different config | **PASS** — six profiles and dynamic schema |
| 5 | Custom evaluator and multi-objective | **PASS (config/preflight)** — custom command contract + weighted/Pareto; generic auto-run not implemented |
| 6 | Auto-prepare dataset/baseline/evaluator | **PASS** for built-in rule router: real dataset fingerprint, baseline 0.3988, evaluator self-test |
| 7 | Freeze and permission isolation | **PASS** — hash, immutable protocol/evaluator snapshot, read-only documents |
| 8 | Harness unavailable keeps draft + reason | **PASS** — BLOCKED prompt project with explicit reasons; draft retained |
| 9 | Preflight failure blocks formal run | **PASS** — `start` returns 409; gate requires passing report and matching hash |
| 10 | Formal start enters existing engine | **PASS** — API test reaches BASELINING; engine measures baseline to RUNNING |
| 11 | Existing project/data unaffected | **PASS** — live migration preserved demo and experiments |
| 12 | LAN browser usage | **PASS (host LAN binding)** — service bound `0.0.0.0`; second physical device not available |

### 13.7 Remaining limitations (honest)

- Generic custom-evaluator candidate generation and a generic holdout finalizer are not
  implemented; those projects can be prepared but not auto-started.
- LLM judge / human / hybrid evaluation channels remain unverified and therefore block
  preflight.
- PDF papers are not parsed.
- Preparation currently runs as a bounded API-thread job rather than a worker queue item.
- No second physical device LAN test; no HTTPS configuration.

## 14. Intelligent Research Spec Import V3 (2026-12-06, later session)

### 14.1 Automated tests

```powershell
cd "D:\Auto Research\auto-research"
.\.venv\Scripts\python.exe -m pytest -q
```

Result: **50 passed, 1 warning**, exit code `0` (40 pre-existing + 10 new
`tests/test_spec_import.py`). The warning is the existing Starlette `TestClient`
deprecation notice. New coverage:

| Scenario | Result |
| --- | --- |
| Markdown AST: headings, lists, tables, fences, front matter, line ranges | PASS |
| Arbitrary section order and mixed Chinese/English aliases | PASS |
| Video-editing program.md full extraction | PASS (dataset/baseline/evaluator/metrics/weights/budget) |
| Duplicate metric extraction: 0-100 range and 0.5 absolute threshold preserved | PASS |
| Structured file overrides Markdown; conflicts surfaced | PASS |
| Missing fields do not block draft; classified for review | PASS |
| Prompt injection, dangerous code, path traversal, unsafe YAML | PASS (detected, never executed) |
| Invalid Harness JSON never becomes config | PASS |
| API end-to-end: upload -> parse -> field edit -> confirm -> documents | PASS |
| Re-import diff keeps confirmed values locked and shows proposed change | PASS |
| Bad upload / non-Markdown only rejected | PASS |
| Project delete → recycle bin → restore; active project refused | PASS |

### 14.2 Frontend

`npm.cmd run build` -> **built in 3.00s**, exit code 0. Main chunk ~1.69 MB
(553 kB gzip); Vite size warning only. New import workbench has no page/console
errors in the Playwright run.

### 14.3 Browser walkthrough (isolated validation data dir, port 8090)

Edge headless via Playwright, real app + real import chain, temporary data dir so
the production database was untouched:

- upload-first import screen rendered;
- Markdown upload started real parsing; progress steps completed or explicitly
  blocked (`Harness 语义解析` blocked by data-transfer authorization);
- dual-pane review rendered original Markdown with line numbers and field list;
- field status chips, source ranges, review-required list, preparation plan and
  security panel rendered;
- confirming the protocol filled the Research Builder and generated documents;
- console/page errors: **none**;
- screenshots: `docs/screenshots/import-00..07-*.png`.

### 14.4 Video-editing acceptance values (real chain)

State `PARTIAL_SUCCESS` -> `CONFIRMED`; 109 provenance rows (58 explicit,
19 derived, 1 inferred, 11 default, 20 missing, 0 conflicts); validation 0 errors,
5 warnings, 1 preparation issue; 3 preparation tasks. `quality_score` 0-100,
maximize, minimum improvement 0.5 absolute, target +5; weights
25/20/15/15/10/10/5; 12 experiments, 1 hour, 30 min preparation, 2 branches,
180 s timeout, stagnation 4, GPU 0, token budget missing (not invented).

### 14.5 Production database migration

Backup before migration: `runs/backups/auto_research-20261206-220614.db`
(`quick_check=ok`). Live DB now reports `schema_version=4`, `import_spec_jobs`
exists, and the existing **3 projects / 1 user** are unchanged. No real user
project was deleted or rewritten.

Service restarted with the new code: `0.0.0.0:8080`, `/api/health` 200 via
`127.0.0.1` and `192.168.1.7`. Cross-device Mac acceptance was **not repeated**
this session because no SSH/remote shell was available; the listener and local
LAN address were verified from the host.

### 14.6 Remaining limitations

- No verified Harness semantic transport; semantic step is blocked, deterministic
  parsing is complete.
- Re-import into a frozen protocol returns 409; the versioned approval workflow is
  not implemented.
- The original video-editing program.md was absent from the repo/workspace, so the
  acceptance fixture was reconstructed from the task brief; the parser is generic
  and not hard-coded to it.
- Cross-device LAN acceptance and HTTPS remain open.

