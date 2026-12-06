# Implementation Plan & Status

Updated: 2026-12-06. Status vocabulary: **DONE / PARTIAL / BLOCKED / NOT_RUN**.
No phase is marked DONE unless the corresponding behavior was executed on this host.

## Phase 0 — Environment & Harness PoC

| Item | Status | Evidence |
| --- | --- | --- |
| OS/CPU/RAM/disk detection | DONE | Windows 11 26200; i5-14490F; 15.8 GB; D: 468 GB free |
| Python/Node/Git/Docker/WSL | DONE | Python 3.12.12; Node 22.19.0; Git 2.52 (bundled); Docker/WSL absent |
| GPU/driver/CUDA | DONE | RTX 5060 Ti 8 GB; driver 610.88; CUDA driver 13.3 |
| CUDA kernel smoke test | DONE | PTX vector-add PASS (artifact recorded by UI) |
| WorkBuddy discovery | DONE | v5.12.3, running, CLI present, config dir present |
| 千问工作 discovery | DONE | v2.4.4, running, config dir present |
| 豆包工作 discovery | DONE | v2.38.25, running, config dir present |
| Real harness round-trip (H01–H03) | **BLOCKED** | requires user-side client configuration/login |
| Automatic trigger (H04) | **BLOCKED** | depends on H01–H03; no verified interface |
| MCP bridge protocol | DONE | stdio initialize/tools/list PASS; HTTP claim/submit/duplicate PASS |
| File handoff implementation | DONE | atomic inbox/outbox, quarantine, schema validation |
| Capability registry | DONE | `docs/HARNESS_CAPABILITIES.md` + `configs/harness_capabilities.json` |

## Phase 1 — Research Engine MVP

| Item | Status | Evidence |
| --- | --- | --- |
| Config validation | DONE | API validates demo/evaluator/budget; CLI `validate` |
| SQLite schema + WAL | DONE | 27 tables, migrations, indices |
| Project state machine | DONE | transition validation + tests |
| Task protocol / envelope | DONE | `integrations/shared/task_envelope.schema.json` |
| Deterministic CPU demo | DONE | baseline → 12 experiments → holdout → report |
| Protected evaluator | DONE | data-only candidates, holdout env guard, worker deny |
| Decisions & memory | DONE | accept/reject decisions, findings, semantic/failure memory |
| Budget & checkpoints | DONE | reservations, hard counters, run recovery |
| Git snapshots | DONE | baseline + one branch/commit per experiment |
| Reproduce | DONE | CLI re-execution matched stored score 0.8280 |
| Mock adapter | DONE (test-only) | not exposed as a UI project mode |

## Phase 2 — Web + LAN MVP

| Item | Status | Evidence |
| --- | --- | --- |
| Real dashboard | DONE | Playwright walkthrough, real API data |
| Project workspace & controls | DONE | start/pause/resume/stop via API + worker |
| Experiment ledger/detail | DONE | filters, diff, decision, artifacts, reproduce |
| SSE events | DONE | live stream + Last-Event-ID replay logic |
| Auth & CSRF | DONE | setup/login/session/CSRF tests |
| GPU/CPU monitor | DONE | psutil + nvidia-smi |
| LAN binding | PARTIAL | local interface access verified; second device NOT_RUN |
| Browser-close durability | DONE | worker is a separate process and keeps running |
| HTTPS | NOT_RUN | reverse-proxy recipe documented; not configured |

## Phase 3 — Three-Harness Integration

| Item | Status | Evidence |
| --- | --- | --- |
| WorkBuddy adapter path | PARTIAL | discovery + MCP/file/manual; round-trip blocked |
| 千问工作 adapter path | PARTIAL | same; internal auth tokens untouched |
| 豆包工作 adapter path | PARTIAL | same; no CLI found |
| Worker prompts & MCP configs | DONE | `integrations/*` |
| Capability registry | DONE | generated from observation |
| Routing/fallback | PARTIAL | broker primitives + task queue; no auto-trigger |
| Manual import | DONE | schema-validated, nonce verification, audit |
| Research Chat | DONE | structured read-only DB Q&A (no model calls) |
| Literature | BLOCKED | requires verified retrieval; no fabricated citations |
| Report | DONE | Markdown from DB, limitations included |

## Phase 4 — Parallel Research & GPU

| Item | Status | Evidence |
| --- | --- | --- |
| Multi-branch schema | DONE | branch table + workspace refs |
| Parallel branch engine | PARTIAL | one active experiment per project; branches sequential |
| Harness/CPU/GPU/IO queues | PARTIAL | GPU admission + serialization helpers; no GPU workload yet |
| GPU OOM handling | PARTIAL | supervised OOM probe implemented; run result recorded |
| Cross-harness context packet | PARTIAL | envelope + context packet; handoff untested |
| Branch merge + independent validation | NOT_RUN | requires multiple accepted branches |

## Phase 5 — Real Prompt/Workflow Optimization

| Item | Status | Reason |
| --- | --- | --- |
| Prompt demo dataset/evaluator | BLOCKED | needs a verified harness and protected evaluator |
| Real model baseline | BLOCKED | no external dispatch verified; no synthetic outputs |
| Prompt optimization loop | NOT_RUN | cannot start without baseline |
| Independent judge/ablation | NOT_RUN | same |

`projects/example_prompt/` contains the protocol and baseline prompt, clearly marked
blocked. The lab intentionally does not produce fake model responses.

## Next actions (in order)

1. User opens each desktop client, imports the MCP stdio config/token, and runs one
   `Test round-trip`; import the nonce result. Mark H01–H03 PASS only on a match.
2. Verify scheduled pull with a low-frequency, single-claim task; never high-frequency
   token burning.
3. Add a protected prompt evaluator and dataset; run a real baseline through the
   verified harness.
4. Install Docker/WSL (or a dedicated VM) before enabling any candidate code execution;
   integrate Git worktrees with the sandbox.
5. Verify LAN access from a second authorized device and, if long-term, put HTTPS in
   front of the app.
6. Run multi-branch/merge experiments and GPU workloads once the above boundaries exist.

## Deliberately not implemented

- Private client API reverse engineering, cookie/token harvesting, GUI auto-clicking of
  security prompts, vendor rate-limit bypass.
- Fake "online" harness states or simulated experiment metrics.
- Automatic firewall/router changes, public exposure, or silent paid API usage.
- Deleting best solutions/evidence to save disk.