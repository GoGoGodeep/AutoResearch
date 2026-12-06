import json
import os
from pathlib import Path

import pytest

from auto_research.evaluation.rule_router import (
    BASELINE_CONFIG,
    build_dataset,
    config_hash,
    evaluate_config,
    propose_candidate,
)


def test_dataset_is_deterministic():
    a = build_dataset()
    b = build_dataset()
    assert a["sha256"] == b["sha256"]
    assert len(a["dev"]) == 1200
    assert len(a["holdout"]) == 500


def test_baseline_and_candidate_real_metrics():
    base = evaluate_config(BASELINE_CONFIG, bootstrap_rounds=40)
    assert 0.0 <= base["baseline"]["macro_f1"] <= 1.0
    assert base["dataset"]["n"] == 1200
    cand = propose_candidate(BASELINE_CONFIG, set(), 1)
    res = evaluate_config(cand.config, bootstrap_rounds=40)
    assert res["improvement"] > 0
    assert res["bootstrap"]["p_improved"] >= 0.8
    assert res["candidate"]["avg_latency_ms"] < 5.0


def test_candidate_configs_are_data_only_and_bounded():
    cand = propose_candidate(BASELINE_CONFIG, set(), 2)
    assert isinstance(cand.config, dict)
    json.dumps(cand.config)
    h = config_hash(cand.config)
    assert len(h) == 64


def test_holdout_guard(monkeypatch):
    from auto_research.experiments import runner

    cfg = Path(os.environ["AR_DATA_DIR"]) / "guard.json"
    cfg.write_text(json.dumps(BASELINE_CONFIG), encoding="utf-8")
    monkeypatch.delenv("AR_ALLOW_HOLDOUT", raising=False)
    rc = runner.main(["--config", str(cfg), "--split", "holdout", "--bootstrap-rounds", "20"])
    assert rc == 3