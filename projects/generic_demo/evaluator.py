"""Deterministic independent evaluator for the generic command-project demo."""
from __future__ import annotations

import json
import os
from pathlib import Path


def _load_rows(path: str, key: str) -> list[dict]:
    text = Path(path).read_text(encoding="utf-8").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(data, dict):
        rows = data.get(key, [])
        return rows if isinstance(rows, list) else []
    return data if isinstance(data, list) else []


def main() -> int:
    labels = _load_rows(os.environ["AR_LABELS"], "labels")
    predictions = _load_rows(os.environ["AR_PREDICTIONS"], "predictions")
    by_id = {str(row.get("id")): row.get("prediction") for row in predictions}
    total = 0
    correct = 0
    for row in labels:
        key = str(row.get("id"))
        if key not in by_id:
            continue
        total += 1
        if by_id[key] == row.get("label"):
            correct += 1
    accuracy = (correct / total) if total else 0.0
    quality = round(accuracy * 100.0, 4)
    payload = {
        "metrics": {"quality_score": quality, "accuracy": round(accuracy, 6)},
        "score": quality,
        "n": total,
    }
    out = Path(os.environ["AR_OUT"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())