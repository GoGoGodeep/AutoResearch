# ADR 0004 — Store evidence, not just telemetry

## Context

Research claims must be reproducible and auditable. Logs and metrics that live only in
UI state or model messages cannot be trusted or replayed.

## Decision

Use content-addressed artifacts (SHA-256) plus a Git snapshot per experiment. Every
result links to its config, stdout/stderr, evaluation JSON, commit, dataset hash and
decision reason. Reports are generated from SQLite, not from model prose.

## Consequences

- Evidence survives browser/server restarts and can be verified.
- Disk usage grows; the system never auto-deletes best solutions or evidence.
- A filesystem SHA fallback is used if Git is unavailable, clearly recorded.
- Holdout evidence is stored but never exposed to workers or per-sample UI views.