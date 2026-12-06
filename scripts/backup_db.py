"""Create a consistent SQLite backup plus a manifest. Never deletes data."""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from auto_research.config import get_settings  # noqa: E402


def main() -> int:
    s = get_settings()
    s.ensure_dirs()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = s.backups_dir / f"auto_research-{stamp}.db"
    src = sqlite3.connect(s.db_path)
    dst = sqlite3.connect(target)
    with dst:
        src.backup(dst)
    check = dst.execute("PRAGMA quick_check").fetchone()[0]
    dst.close()
    src.close()
    manifest = {
        "created_at": stamp,
        "db": target.name,
        "quick_check": check,
        "artifact_store": str(s.artifacts_dir),
    }
    (s.backups_dir / f"manifest-{stamp}.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"backup: {target}  quick_check={check}")
    return 0 if check == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())