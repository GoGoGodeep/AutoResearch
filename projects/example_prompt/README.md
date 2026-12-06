# Prompt optimization demo (requires a verified harness)

This demo is intentionally **not runnable yet**. It requires a real model/harness
round-trip and an independent evaluator. The lab will not fabricate model responses
or claim an optimization gain.

## Research goal

Improve task success on a fixed support-triage dataset by changing only the prompt
and context strategy. Hard constraint: latency under 30 seconds and no data sent
to a provider the user has not authorized.

## Required setup

1. Complete a harness round-trip (MCP pull or file handoff) for at least one provider.
2. Create a dataset split with dev/validation/holdout; labels must not reach the
   research agent.
3. Implement an evaluator that runs the frozen prompt over the dataset, parses strict
   JSON, and scores accuracy/macro-F1. If an LLM judge is used, it must be blind,
   order-randomized, repeated and calibrated against human samples.
4. Register the evaluator as a protected profile before starting the project.

## Allowed research actions

- Rewrite the prompt (structure, role, constraints, examples).
- Change context selection / few-shot examples.
- Propose batch inference strategies.
- Report failure modes with evidence.

## Prohibited

- Reading holdout labels or per-sample diagnostics.
- Self-reporting scores without an actual run.
- Sending private data to an unapproved endpoint.
- Using a different model for the final verification than the protocol specifies.

## Status

`BLOCKED` until a harness and evaluator are verified. This is visible in the UI;
no demo metrics are shown.