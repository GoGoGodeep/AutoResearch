# example_cpu — deterministic rule router

This is the only demo that runs end-to-end without a desktop harness.

- **Real computation**: candidate rule configs are evaluated on 1,200 dev samples by a fixed evaluator.
- **Protected holdout**: 500 samples are evaluated once after the search freezes.
- **No mock data**: every number in the UI/report comes from a measured evaluation.
- **Data-only candidates**: the executor never imports candidate code.

Run it from the Web UI (Start) or:

```powershell
autoresearch run --project prj_demo_cpu
```

Observed reference run on this machine (12 experiments): baseline dev macro-F1 0.3988,
best dev 0.8308, holdout 0.8162 (verified, Δ +0.3978 vs holdout baseline 0.4184).
These numbers depend on the deterministic dataset and evaluator, not on any model.

Files:

- `program.md` — research rules and protected boundaries.
- `baseline.json` — baseline rule configuration.
- `project.json` — importable project definition.
- `dataset_manifest.json` — generated dataset hash after the first baseline.