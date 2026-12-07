"""Fixed-threshold baseline for the generic command-project demo."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main() -> int:
    if "--self-test" in sys.argv:
        print("baseline self-test ok")
        return 0
    public = json.loads(Path(os.environ["AR_PUBLIC"]).read_text(encoding="utf-8"))
    predictions = [
        {"id": item["id"], "prediction": 1 if item["score"] * item["weight"] >= 0.65 else 0}
        for item in public.get("items", [])
    ]
    Path(os.environ["AR_PREDICTIONS"]).write_text(
        json.dumps({"predictions": predictions}, ensure_ascii=False), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())