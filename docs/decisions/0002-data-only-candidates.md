# ADR 0002 — Data-only candidates; no arbitrary code execution

## Context

The host has no container runtime or WSL. The spec requires a real isolation boundary
before executing generated code. Running LLM-generated Python directly on the host
would violate the security requirement.

## Decision

Ship a deterministic rule-router demo where candidates are JSON parameter sets. The
trusted runner validates the schema and evaluates it. No candidate code is imported or
executed. Code-based research projects remain disabled until a verified container/VM
boundary exists.

## Consequences

- The demo can run safely and reproducibly on CPU today.
- The system cannot yet host arbitrary SWE/ML candidate code.
- The UI and capability registry state this limitation explicitly.
- Reproducibility is still strong: config hash, dataset hash, evaluator hash, commit and
  measured metrics are stored.