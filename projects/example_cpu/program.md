# Program: Deterministic Rule Router (example_cpu)

## Objective

Improve macro-F1 on the fixed synthetic support-router dev split while keeping
mean inference latency below 5 ms.

## Allowed changes

- Rule weights for the keyword features defined in `src/auto_research/evaluation/rule_router.py`.
- Class biases and tie-break order.
- No code changes to the evaluator, dataset generator, holdout labels or runner.

## Evaluation protocol

- Dataset: `synthetic_support_router_v1`, deterministic seed `20261206`.
- Dev split: 1200 samples for iteration.
- Holdout split: 500 samples, evaluated once after the search freezes.
- Primary metric: macro-F1 (maximize).
- Significance: paired bootstrap, 160 rounds, 3 seeds; minimum improvement 0.01.
- Hard constraint: average latency <= 5 ms.

## Rules

1. One variable per experiment. Multi-variable changes require ablation.
2. Every result is persisted, including negative results.
3. Self-reported metrics from an agent are not accepted; only the trusted runner counts.
4. No candidate code is executed; candidate artifacts are data-only JSON.
5. Do not read, print or transmit holdout samples or labels.
6. Stop when budget, no-improvement window or user stop condition is reached.
7. Do not claim generalization from dev results; only holdout verification can upgrade a finding.