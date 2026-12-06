# Test & Acceptance Report

Date: 2026-12-06 (Asia/Shanghai). Host: Windows 11 26200, i5-14490F, 15.8 GB RAM,
RTX 5060 Ti 8 GB (driver 610.88), Python 3.12.12, Node 22.19.0.

Evidence rule: a check is PASS only if it was actually executed on this host. Mock
tests, unit tests, real hardware tests and real harness tests are listed separately.
QwenWork MCP pull and file-handoff round-trips are PASS with nonce-matched tasks;
no harness auto-trigger is claimed.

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
| Real desktop agent round-trip (H02 QwenWork MCP pull) | **PASS** — `task_7b7e9cc9e06e`, nonce matched |
| Real desktop agent round-trip (H02 QwenWork file handoff) | **PASS** — `task_333725ac03ae`, nonce matched |
| Real desktop agent round-trip (H01/H03) | **BLOCKED** — WorkBuddy/Doubao client import not completed |
| Automatic trigger (H04) | **BLOCKED** — depends on H01–H03 |
| Cross-harness handoff (H05) | **PARTIAL** — context packet + file/MCP implemented, no real agent handoff |

Health check attempted:

```powershell
autoresearch token create --name workbuddy --provider workbuddy
autoresearch harness test --provider workbuddy --mode manual
```

A real QwenWork selftest task was claimed and submitted through the registered stdio MCP
bridge; the returned nonce matched and the task completed. WorkBuddy and Doubao self-test
tasks remain `WAITING_FOR_HARNESS` until their clients import the prepared configuration.
The Agent Center keeps `external trigger: unverified` for auto-trigger.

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
| H01 | WorkBuddy real task | **BLOCKED** | installed/running; MCP config written, client restart/trust pending |
| H02 | 千问工作 real task | **PASS** | MCP pull `task_7b7e9cc9e06e`; file handoff `task_333725ac03ae`; nonces matched |
| H03 | 豆包工作 real task | **BLOCKED** | installed/running; custom connector import pending |
| H04 | Auto trigger | **BLOCKED** | depends on H01–H03; no verified interface |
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




