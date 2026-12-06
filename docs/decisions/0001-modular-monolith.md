# ADR 0001 — Modular monolith + separate research worker

## Context

Single workstation, one user, SQLite, no Docker/WSL. The Web API and research engine
have different lifetimes: the browser may close, but research must continue.

## Decision

Use one Python package with a FastAPI API process and a separate worker process, both
sharing SQLite WAL. Do not introduce Redis/Kafka/microservices. Guard the data
directory with an OS advisory lock so only one worker runs.

## Consequences

- Simple operations and backup (one DB + artifact directory).
- No cross-process in-memory state; all coordination is transactional SQL.
- Scale-out is not supported, which is acceptable for a personal lab.
- A worker crash is recoverable by starting it again; in-flight runs are marked
  `interrupted` and reconciled, never blindly replayed.