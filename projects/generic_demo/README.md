# Generic Command Demo

A self-contained project that proves the generic execution path:

- `generate.py` — deterministic 120-item benchmark (dev 72 / validation 24 / holdout 24).
- `baseline.py` — fixed-threshold baseline (public features only).
- `candidate.py` — config-driven candidate (`threshold`, `weight_scale`); it never sees labels.
- `evaluator.py` — independent deterministic evaluator (`quality_score`, `accuracy`).
- `research.yaml` — protocol, baseline/evaluator contracts and the config grid.

## Run the end-to-end regression

```powershell
cd "D:\Auto Research\auto-research"
.\.venv\Scripts\python.exe -m pytest tests\test_generic_engine.py -q
```

The test creates a project, seeds these files into its workspace, freezes the
protocol, runs preflight, starts the engine and drives it to `COMPLETED`.

Expected result:

- baseline `quality_score` ≈ 95.83
- best dev `quality_score` > baseline
- one holdout pass: candidate 100.00 vs baseline 95.83, `verified=true`
- report stored in `final_json.report.markdown`

## Contract

Candidate/baseline commands read `AR_PUBLIC`, `AR_CONFIG`, `AR_SPLIT` and write
`AR_PREDICTIONS`. The evaluator reads `AR_LABELS`, `AR_PREDICTIONS` and writes
`AR_OUT`. Candidate code is trusted project code; the platform only supplies
public data and config, never labels. Holdout is evaluated once after search
freeze.

This is a synthetic benchmark; results do not represent real business quality.
The custom evaluator does not run a paired bootstrap unless it reports a
p-value, so the report does not claim statistical significance.