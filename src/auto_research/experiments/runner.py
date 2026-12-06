"""Trusted experiment runner (separate process).

Usage:
  python -m auto_research.experiments.runner --config cfg.json --split dev --out result.json
The holdout split requires AR_ALLOW_HOLDOUT=1 and is only invoked by the finalizer.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from ..evaluation.rule_router import (
    BASELINE_CONFIG,
    config_hash,
    dataset_fingerprint,
    evaluate_config,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--split", default="dev", choices=["dev", "holdout"])
    parser.add_argument("--seed", type=int, default=20261206)
    parser.add_argument("--bootstrap-rounds", type=int, default=200)
    parser.add_argument("--bootstrap-seed", type=int, default=11)
    parser.add_argument("--out")
    args = parser.parse_args(argv)

    if args.split == "holdout" and os.environ.get("AR_ALLOW_HOLDOUT") != "1":
        print("holdout access denied: finalizer token missing", file=sys.stderr)
        return 3

    cfg_path = Path(args.config)
    if not cfg_path.exists() or cfg_path.stat().st_size > 512 * 1024:
        print("invalid config file", file=sys.stderr)
        return 2
    try:
        config = json.loads(cfg_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"invalid json: {exc}", file=sys.stderr)
        return 2

    try:
        result = evaluate_config(
            config,
            split=args.split,
            seed=args.seed,
            bootstrap_rounds=max(20, min(1000, args.bootstrap_rounds)),
            bootstrap_seed=args.bootstrap_seed,
        )
    except ValueError as exc:
        print(f"evaluation rejected: {exc}", file=sys.stderr)
        return 2

    result["evaluator"] = {
        "profile": "fixed_rule_router_evaluator_v1",
        "trusted_process": True,
        "candidate_code_executed": False,
        "config_hash": config_hash(config),
        "baseline_config_hash": config_hash(BASELINE_CONFIG),
        "dataset_fingerprint": dataset_fingerprint(args.seed),
        "holdout_guard": args.split != "holdout",
    }
    encoded = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        tmp.write_text(encoded, encoding="utf-8")
        tmp.replace(out)
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())