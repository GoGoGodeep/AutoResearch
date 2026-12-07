"""Config-driven candidate for the generic command-project demo.

The candidate is data/config-only: it reads public features and a config JSON,
then writes predictions. It never sees labels or the holdout split.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def main() -> int:
    public = json.loads(Path(os.environ["AR_PUBLIC"]).read_text(encoding="utf-8"))
    config = json.loads(Path(os.environ["AR_CONFIG"]).read_text(encoding="utf-8"))
    threshold = float(config.get("threshold", 0.65))
    weight_scale = float(config.get("weight_scale", 1.0))
    predictions = [
        {
            "id": item["id"],
            "prediction": 1 if item["score"] * item["weight"] * weight_scale >= threshold else 0,
        }
        for item in public.get("items", [])
    ]
    Path(os.environ["AR_PREDICTIONS"]).write_text(
        json.dumps({"predictions": predictions}, ensure_ascii=False), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())