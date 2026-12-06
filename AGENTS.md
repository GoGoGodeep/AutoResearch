# AGENTS.md — Engineering rules

This file is the operating manual for anyone (human or agent) changing Auto Research Lab.
The product spec is `SPEC.md`. Architecture is `docs/ARCHITECTURE.md`.

## Non-negotiable rules

1. **Never fabricate evidence.** Do not invent metrics, harness capabilities, task
   states, token usage, experiment results, URLs or "PASS" statuses.
2. **Protected evaluation.** Do not let candidate code/configs read holdout labels,
   modify the evaluator, or write result files. Data-only candidates stay data-only until
   a verified sandbox exists.
3. **No private client access.** Do not reverse-engineer desktop IPC, read auth
   databases/cookies/tokens, click security confirmations, or bypass vendor quotas.
4. **Respect the two-process design.** The API must not start research loops; the worker
   must not serve HTTP. One worker per data directory (`worker.lock`).
5. **Preserve user files.** Do not delete `runs/`, evidence, backups or unrelated files.
   Use recoverable operations and ask before destructive changes.
6. **Secrets stay out.** Never put tokens/passwords in prompts, logs, goals, configs,
   chat messages or artifacts. `.env` is not committed.
7. **Honest status vocabulary.** `verified / unverified / unsupported / blocked /
   not_run`; UI badges must match the registry.

## Environment

- Windows 11, Python 3.12 at `.venv`, Node 22, Git 2.52 (bundled/auto-detected).
- No Docker, no WSL. Do not assume a container sandbox.
- GPU: single RTX 5060 Ti 8 GB; GPU work is globally serialized; reserve 1 GiB.
- Data dir: `runs/` (gitignored). Config: `configs/default.yaml`, env overrides `AR_*`.

## Commands

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m auto_research.cli doctor
.\.venv\Scripts\python.exe -m auto_research.cli serve --port 8080
.\.venv\Scripts\python.exe -m auto_research.cli worker
cd web; npm.cmd run build
.\.venv\Scripts\python.exe scripts\harness_report.py
.\.venv\Scripts\python.exe scripts\backup_db.py
```

## Code style

- Python: 3.11+ syntax, type hints on public functions, `from __future__ import annotations`.
- DB access through `db.tx()` for writes; never hold a transaction while running a
  subprocess or waiting on an external harness.
- All ids use prefixes (`prj_`, `exp_`, `run_`, …), timestamps are UTC ISO-8601 `Z`.
- Events are emitted inside the transaction that changes state.
- Paths are resolved with `safe_join`; never trust an agent-supplied path.
- Frontend: React + TypeScript strict, no `any` unless interop requires it, all data from
  the API, empty/error/loading states are mandatory.
- CSS uses the design tokens in `src/styles.css`; do not hardcode one-off colors.

## Changing the schema

- Add tables/columns to `SCHEMA` in `src/auto_research/db.py`.
- Bump `SCHEMA_VERSION` and add an idempotent migration if an existing DB must be
  upgraded. Back up first.
- Update `docs/ARCHITECTURE.md` and the relevant tests.

## Definition of done

- `pytest` passes; frontend `npm run build` passes.
- The affected API/pages were exercised (not just unit-tested).
- No fake/demo data added to production paths; mocks are labeled and test-only.
- Events/audit entries exist for new control actions.
- Docs/test report updated; limitations stated honestly.
- If a harness capability was not exercised, leave it `unverified` and record why.

## Current known blockers

- H01–H03 real round-trips require a user-side desktop client action; no auto-trigger.
- H04 scheduled pull is not verified.
- Prompt optimization demo is blocked pending harness + protected evaluator.
- No container sandbox → arbitrary candidate code execution disabled.
- Cross-device LAN acceptance not run; HTTPS not configured.

Do not “fix” these by weakening the rules. Implement the missing boundary or document
the blocker.