from __future__ import annotations

import hashlib
import json
import mimetypes
from pathlib import Path
from typing import Any

from .config import get_settings, new_id, now_iso
from .db import get_conn, query_one


class ArtifactError(ValueError):
    pass


def safe_join(base: Path, *parts: str) -> Path:
    base = base.resolve()
    target = base.joinpath(*parts).resolve()
    if target != base and base not in target.parents:
        raise ArtifactError("path escapes allowed root")
    return target


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def put_bytes(
    data: bytes,
    *,
    kind: str = "file",
    project_id: str | None = None,
    experiment_id: str | None = None,
    suffix: str = "",
    mime: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    if len(data) > settings.max_artifact_bytes:
        raise ArtifactError(f"artifact exceeds {settings.max_artifact_bytes} bytes")
    digest = sha256_bytes(data)
    subdir = settings.artifacts_dir / digest[:2]
    subdir.mkdir(parents=True, exist_ok=True)
    path = subdir / f"{digest}{suffix}"
    if not path.exists():
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    row = query_one("SELECT * FROM artifacts WHERE sha256=? AND kind=? LIMIT 1", (digest, kind))
    if row:
        return row
    aid = new_id("art")
    mime = mime or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    get_conn().execute(
        "INSERT INTO artifacts(id,project_id,experiment_id,kind,path,sha256,size_bytes,mime,immutable,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (aid, project_id, experiment_id, kind, str(path), digest, len(data), mime, 1, now_iso()),
    )
    return query_one("SELECT * FROM artifacts WHERE id=?", (aid,))  # type: ignore[return-value]


def put_text(
    text: str,
    *,
    kind: str = "log",
    project_id: str | None = None,
    experiment_id: str | None = None,
    suffix: str = ".txt",
) -> dict[str, Any]:
    return put_bytes(text.encode("utf-8"), kind=kind, project_id=project_id, experiment_id=experiment_id,
                     suffix=suffix, mime="text/plain; charset=utf-8")


def put_json(
    obj: Any,
    *,
    kind: str = "json",
    project_id: str | None = None,
    experiment_id: str | None = None,
) -> dict[str, Any]:
    return put_bytes(
        json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8"),
        kind=kind,
        project_id=project_id,
        experiment_id=experiment_id,
        suffix=".json",
        mime="application/json",
    )


def get_artifact(aid: str) -> dict[str, Any] | None:
    return query_one("SELECT * FROM artifacts WHERE id=?", (aid,))


def read_bytes(aid: str) -> bytes:
    row = get_artifact(aid)
    if not row:
        raise ArtifactError("artifact not found")
    path = Path(row["path"])
    settings = get_settings()
    if settings.artifacts_dir.resolve() not in path.resolve().parents and path.resolve() != settings.artifacts_dir.resolve():
        raise ArtifactError("artifact path outside store")
    data = path.read_bytes()
    if sha256_bytes(data) != row["sha256"]:
        raise ArtifactError("artifact hash mismatch")
    return data


def read_text(aid: str, limit: int = 2_000_000) -> str:
    return read_bytes(aid)[:limit].decode("utf-8", errors="replace")