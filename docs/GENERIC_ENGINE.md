# Generic Engine（P1）：从 rule_router 解耦

Status: implemented on 2026-12-06. This document describes the execution
contracts, the generic command-project loop, and the end-to-end fixture.

## 1. Interfaces

`research/execution/base.py` defines three runtime-checkable protocols:

```text
CandidateSource.propose(best_config, used_configs, round_index)
  -> CandidateProposal(config, move, rationale, metadata)

EvaluatorAdapter.evaluate(config, split, label, baseline, allow_holdout)
  -> EvaluationResult(ok, score, metrics, primary_metric, n, duration, stdout, ...)

HoldoutFinalizer.finalize(baseline_config, best_config, baseline_score,
                          direction, minimum_improvement)
  -> {valid, verified, baseline, candidate, improvement, ...}
```

`research/execution/rule_router.py` wraps the existing rule-router
`propose_candidate` / runner / bootstrap as `RuleRouterSource`,
`RuleRouterEvaluator`, `RuleRouterHoldoutFinalizer`.

`research/execution/command.py` provides the generic implementations:
`ConfigGridSource`, `CommandEvaluator`, `CommandHoldoutFinalizer`.

## 2. Engine dispatch

`Engine.step_project()` dispatches on `config_json.execution_adapter`:

- `rule_router` — the original demo path (unchanged, regression protected).
- `command` — `research/generic_engine.py` (new).

The top-level `rule_router` import in `engine.py` was removed; the legacy path
loads it lazily through `_rule_router_api()`. The generic path never imports
`rule_router`.

`research/preparation.py` writes `execution_adapter` into the frozen engine
config. `research/quickstart.py` and the project start API accept the
`command` adapter once preflight passes.

## 3. Generic project contract

Dataset (`dataset.path`, resolved inside the project repo):

```json
{
  "items": [{"id": "i001", "score": 0.42, "weight": 1.1, "label": 1}],
  "splits": {"dev": ["i001"], "validation": [], "holdout": []}
}
```

`label_field` defaults to `label`. The engine writes per-split files:

- `public.json` — item fields with the label removed;
- `labels.json` — `{"labels": [{"id": ..., "label": ...}]}`;
- `config.json` — the candidate config.

Candidate / baseline commands receive only:

```text
AR_WORKSPACE, AR_PUBLIC, AR_CONFIG, AR_PREDICTIONS, AR_SPLIT, AR_MODE
```

and write `AR_PREDICTIONS`:

```json
{"predictions": [{"id": "i001", "prediction": 1}]}
```

The evaluator receives `AR_LABELS`, `AR_PREDICTIONS`, `AR_OUT` and writes:

```json
{"metrics": {"quality_score": 98.6, "accuracy": 0.986}, "score": 98.6}
```

Labels are never passed to the candidate; holdout is evaluated once after the
search freezes. Candidate code is trusted project code; the platform only
supplies data/config. Agent-generated candidate code is not executed.

## 4. Generic loop

`generic_engine.py` implements:

- baseline: run `dataset.generator` if the dataset is missing, run the
  baseline command, evaluate on dev, persist `baseline_json`
  (score/metrics/dataset/evaluator), update branch/project best;
- cycle: budget/no-progress checks, `ConfigGridSource` proposal, generic
  hypothesis/plan/run rows, evaluator on dev, result/decision rows,
  accept/reject, best update, findings/research memory;
- finalize: one holdout baseline + candidate evaluation, `final_json`
  (valid/verified/baseline/candidate/improvement), `COMPLETED`, report artifact.

Primary metric, direction and minimum improvement come from the protocol, not
from hardcoded `macro_f1`. Constraints are evaluated against the evaluator
metrics. If the evaluator does not report a p-value, the report does not claim
statistical significance.

`generic_reporting.py` produces a real Markdown report from the database:
baseline, experiments/decisions, best dev, holdout, findings, limitations and
reproduction data. `reporting.generate_report()` dispatches to it when
`execution_adapter == "command"`.

## 5. Fixture and acceptance

Fixture: `projects/generic_demo/`

- `generate.py` — 120-item deterministic benchmark (72/24/24).
- `baseline.py` — fixed-threshold baseline (public features only).
- `candidate.py` — config-driven candidate (`threshold`, `weight_scale`).
- `evaluator.py` — independent deterministic `quality_score` / `accuracy`.
- `research.yaml` — protocol, commands, config grid and resources.

Regression: `tests/test_generic_engine.py`.

End-to-end result (temporary validation data dir):

| Item | Result |
| --- | --- |
| Preflight | 8 pass / 2 warn / 0 fail / 2 skip |
| Baseline dev | quality_score 95.8333 |
| Best dev | quality_score 98.6111 |
| Holdout baseline | 95.8333 |
| Holdout candidate | 100.0 |
| Holdout verified | true |
| Experiments | 5 candidate results + 1 holdout plan |
| Project state | COMPLETED |
| Report | `final_json.report.markdown` with `执行适配器：command` |

The test also asserts the generic workspace is not seeded with
`configs/baseline.json` (rule-router demo files).

## 6. Limitations

- The generic engine executes **trusted project commands** with data-only
  configs. It does not generate arbitrary candidate code; a sandboxed code
  candidate path is future work.
- Custom evaluator statistical testing is limited to a p-value supplied by the
  evaluator. The fixture is deterministic and reports no significance claim.
- `builtin.classification` is not wired into the generic adapter yet; the
  fixture uses `command.custom`.
- GPU/model-training protocols still require their own adapters and sandbox.
- The legacy rule-router path remains for compatibility; the generic path is
  selected by `execution_adapter=command`.
- The generic report is intentionally conservative: it lists negative results
  and limitations rather than claiming unmeasured improvements.