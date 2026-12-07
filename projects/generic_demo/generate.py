"""Deterministic synthetic benchmark for the generic command-project demo."""
from __future__ import annotations

import json
import os
from pathlib import Path


def main() -> int:
    out = Path(os.environ.get("AR_DATASET") or "data/dataset.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    items = []
    for i in range(120):
        score = round(((i * 37) % 100) / 100, 4)
        weight = round(0.60 + ((i * 17) % 90) / 100, 4)
        noise = round(((i * 29) % 10) / 100, 4)
        label = 1 if score * weight + noise * 0.1 >= 0.70 else 0
        items.append({"id": f"i{i:03d}", "score": score, "weight": weight, "label": label})
    ids = [item["id"] for item in items]
    payload = {
        "name": "generic_threshold_benchmark_v1",
        "items": items,
        "splits": {
            "dev": ids[:72],
            "validation": ids[72:96],
            "holdout": ids[96:],
        },
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {len(items)} items to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())