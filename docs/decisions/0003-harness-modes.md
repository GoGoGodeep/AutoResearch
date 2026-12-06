# ADR 0003 — Harness modes are capability-negotiated, not assumed

## Context

The three desktop products are installed and running, but none exposes a public,
verified "submit an arbitrary task from another process" API. Reading internal tokens
or reverse-engineering private IPC would violate the user constraints. MCP is a tool
protocol, not a wake-up mechanism for a dormant desktop agent.

## Decision

Implement four honest modes: MCP pull, file handoff, manual handoff, and a test-only
mock. Official push and scheduled pull are registered as unverified/blocked until a
user-authorized round-trip succeeds. The Agent Center displays installation facts
separately from trigger verification.

## Consequences

- No false "autonomous" claims; tasks remain `WAITING_FOR_HARNESS` until claimed.
- Users can still run real research through manual/file modes.
- The capability registry becomes the source of truth for routing and UI.
- Vendor quotas, login state and cancellation remain user-visible limitations.