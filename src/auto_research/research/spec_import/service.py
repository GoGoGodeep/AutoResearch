"""Import state machine, persistence and review service.

States:
UPLOADED -> PARSING -> EXTRACTING -> SEMANTIC_ANALYZING -> MERGING ->
VALIDATING -> REVIEW_REQUIRED -> CONFIRMED
plus PARTIAL_SUCCESS / BLOCKED / FAILED / CANCELLED.

Every stage is persisted before it runs, so a browser refresh or a server
restart resumes from the database.  The deterministic stages run in a bounded
background thread; semantic analysis only runs through a verified Harness and
with explicit data-transfer authorisation.
"""
from __future__ import annotations

import json
import threading
from typing import Any

import yaml

from ... import db
from ...config import new_id, now_iso
from ...events import emit_on
from ..schema import normalize_protocol, normalize_resources, protocol_hash
from ..types import RESEARCH_TYPES
from . import semantic
from .config_files import parse_config_file
from .consistency import check_candidates
from .extract import extract_all
from .merge import diff_protocol, merge_candidates
from .provenance import (
    Candidate,
    FIELD_REGISTRY,
    PRIORITY_DEFAULT,
    PROJECTION_PATHS,
    display_value,
    get_path,
    get_registry_value,
    is_scientific_field,
)
from .resolve import resolve_missing, value_missing
from .security import has_sensitive_data, scan_security
from .structure import parse_markdown
from .validate import validate_import

MAX_FILE_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024
MARKDOWN_SUFFIXES = {".md", ".markdown", ".txt"}
CONFIG_SUFFIXES = {".yaml", ".yml", ".json"}
SUPPORTED_SUFFIXES = MARKDOWN_SUFFIXES | CONFIG_SUFFIXES
TERMINAL_STATES = {"CONFIRMED", "CANCELLED", "FAILED"}
ACTIVE_STATES = {"UPLOADED", "PARSING", "EXTRACTING", "SEMANTIC_ANALYZING", "MERGING", "VALIDATING"}
_ACTIVE_JOBS: set[str] = set()
_ACTIVE_LOCK = threading.Lock()

STAGES = [
    {"key": "file_received", "label": "文件接收"},
    {"key": "structure", "label": "文档结构解析"},
    {"key": "explicit_fields", "label": "显式字段提取"},
    {"key": "harness_semantic", "label": "Harness 语义解析"},
    {"key": "merge", "label": "配置合并"},
    {"key": "schema", "label": "Schema 校验"},
    {"key": "semantic_validation", "label": "语义校验"},
    {"key": "conflicts", "label": "冲突检测"},
    {"key": "draft", "label": "生成研究草稿"},
]


def _empty_progress() -> dict[str, Any]:
    return {
        "percent": 0,
        "steps": [{**step, "state": "pending", "detail": ""} for step in STAGES],
        "updated_at": now_iso(),
    }


def _progress(row_or_json: Any) -> dict[str, Any]:
    value = row_or_json
    if isinstance(value, str):
        value = db.json_load(value, {})
    progress = value if isinstance(value, dict) and value.get("steps") else _empty_progress()
    if not isinstance(progress.get("steps"), list):
        progress["steps"] = _empty_progress()["steps"]
    return progress


def _set_progress(
    job_id: str,
    *,
    state: str | None = None,
    stage: str | None = None,
    step_key: str | None = None,
    step_state: str | None = None,
    detail: str | None = None,
    percent: int | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    row = db.query_one("SELECT progress_json, state FROM import_spec_jobs WHERE id=?", (job_id,))
    if not row:
        return
    if row["state"] == "CANCELLED" and state not in {None, "CANCELLED", "FAILED"}:
        return
    progress = _progress(row["progress_json"])
    changed = False
    if step_key:
        for step in progress["steps"]:
            if step.get("key") == step_key:
                step["state"] = step_state or step.get("state") or "pending"
                if detail is not None:
                    step["detail"] = detail[:500]
                changed = True
                break
    if percent is not None:
        progress["percent"] = max(0, min(100, int(percent)))
    else:
        done = sum(1 for s in progress["steps"] if s.get("state") in {"done", "skipped"})
        running = sum(1 for s in progress["steps"] if s.get("state") == "running")
        progress["percent"] = int(round((done + running * 0.4) / len(progress["steps"]) * 100))
    progress["updated_at"] = now_iso()
    if extra:
        progress.update(extra)
    fields = ["progress_json=?", "updated_at=?"]
    params: list[Any] = [db.json_dump(progress), now_iso()]
    if stage:
        fields.insert(0, "stage=?")
        params.insert(0, stage)
    if state:
        fields.insert(0, "state=?")
        params.insert(0, state)
    with db.tx() as conn:
        conn.execute(f"UPDATE import_spec_jobs SET {', '.join(fields)} WHERE id=?", (*params, job_id))


def _new_progress_detail(job_id: str, step_key: str, detail: str, percent: int | None = None) -> None:
    _set_progress(job_id, step_key=step_key, step_state="running", detail=detail, percent=percent)


def _validate_files(files: list[dict[str, str]]) -> list[dict[str, str]]:
    if not files:
        raise ValueError("至少需要上传一个研究协议 Markdown 文件")
    total = 0
    clean: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in files:
        name = str(raw.get("filename") or "").strip()
        content = str(raw.get("content") or "")
        if not name:
            raise ValueError("文件名不能为空")
        name = name.replace("\\", "/").split("/")[-1]
        if not name or name in {".", ".."}:
            raise ValueError("非法文件名")
        suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if suffix not in SUPPORTED_SUFFIXES:
            raise ValueError(f"不支持的文件类型：{name}")
        if name in seen:
            raise ValueError(f"重复文件：{name}")
        seen.add(name)
        size = len(content.encode("utf-8"))
        if size > MAX_FILE_BYTES:
            raise ValueError(f"{name} 超过 1MB 上限")
        total += size
        clean.append({"filename": name, "content": content})
    if total > MAX_TOTAL_BYTES:
        raise ValueError("导入内容超过 4MB 上限")
    if not any(("." + f["filename"].rsplit(".", 1)[-1].lower()) in MARKDOWN_SUFFIXES for f in clean):
        raise ValueError("至少需要上传一个 Markdown 研究协议（.md/.markdown/.txt）")
    return clean


def _pick_main(files: list[dict[str, str]]) -> dict[str, str]:
    program = next((f for f in files if f["filename"].lower() == "program.md"), None)
    if program:
        return program
    candidates = [f for f in files if ("." + f["filename"].rsplit(".", 1)[-1].lower()) in MARKDOWN_SUFFIXES]
    return max(candidates, key=lambda f: len(f["content"]))


def create_job(
    project: dict[str, Any],
    files: list[dict[str, str]],
    *,
    allow_external_transfer: bool = False,
    provider: str | None = None,
    mode: str = "deterministic",
    actor: str | None = None,
    run_async: bool = True,
) -> dict[str, Any]:
    if mode not in {"deterministic", "agent_first"}:
        raise ValueError(f"未知导入模式：{mode}")
    if mode == "agent_first" and not allow_external_transfer:
        raise ValueError("agent_first 需要单独授权外部传输：allow_external_transfer=true")
    clean = _validate_files(files)
    main = _pick_main(clean)
    job_id = new_id("impspec")
    version = int(db.query_one(
        "SELECT COALESCE(MAX(version),0) AS v FROM import_spec_jobs WHERE project_id=?",
        (project["id"],),
    )["v"]) + 1
    now = now_iso()
    progress = _empty_progress()
    progress["steps"][0].update({"state": "running", "detail": f"收到 {len(clean)} 个文件"})
    progress["percent"] = 2
    source = {
        "documents": clean,
        "main": main["filename"],
        "allow_external_transfer": bool(allow_external_transfer),
        "provider": provider,
        "mode": mode,
    }
    with db.tx() as conn:
        conn.execute(
            """INSERT INTO import_spec_jobs(
               id,project_id,state,stage,progress_json,files_json,source_json,parsed_json,provenance_json,
               conflicts_json,missing_json,validation_json,review_json,semantic_json,field_decisions_json,
               diff_json,version,error,created_by,created_at,updated_at,confirmed_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job_id, project["id"], "UPLOADED", "file_received", db.json_dump(progress),
                db.json_dump([{"filename": f["filename"], "bytes": len(f["content"].encode("utf-8"))} for f in clean]),
                db.json_dump(source), "{}", "[]", "[]", "{}", "{}", "{}", "{}", "{}", "{}",
                version, None, actor, now, now, None,
            ),
        )
        emit_on(conn, "IMPORT_SPEC_CREATED", project_id=project["id"], payload={
            "job_id": job_id, "files": [f["filename"] for f in clean], "version": version,
        })
    if run_async:
        thread = threading.Thread(target=run_job, args=(job_id,), name=f"spec-import-{job_id}", daemon=True)
        thread.start()
    else:
        run_job(job_id)
    return get_job(job_id, sync=False) or {}


def get_job(job_id: str, *, sync: bool = True) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM import_spec_jobs WHERE id=?", (job_id,))
    if not row:
        return None
    row = dict(row)
    semantic_state = db.json_load(row.get("semantic_json"), {}) or {}
    if sync and semantic_state.get("status") == "queued" and row.get("state") not in TERMINAL_STATES:
        try:
            _sync_semantic_and_revalidate(row)
        except Exception as exc:  # keep the job readable even if a harness sync fails
            with db.tx() as conn:
                conn.execute(
                    "UPDATE import_spec_jobs SET semantic_json=?, error=?, updated_at=? WHERE id=?",
                    (db.json_dump({**semantic_state, "status": "failed", "reason": str(exc)[:1000]}), str(exc)[:2000], now_iso(), job_id),
                )
        row = db.query_one("SELECT * FROM import_spec_jobs WHERE id=?", (job_id,))
        row = dict(row)
    if sync and row.get("state") in ACTIVE_STATES and not (semantic_state.get("status") == "queued"):
        if _stale_seconds(row.get("updated_at")) > 20:
            thread = threading.Thread(target=run_job, args=(job_id,), name=f"spec-import-resume-{job_id}", daemon=True)
            thread.start()
    return _job_view(dict(row))


def _stale_seconds(iso: str | None) -> float:
    if not iso:
        return 1e9
    try:
        from datetime import datetime, timezone

        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())
    except ValueError:
        return 1e9


def list_jobs(project_id: str, limit: int = 20) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT * FROM import_spec_jobs WHERE project_id=? ORDER BY version DESC LIMIT ?",
        (project_id, limit),
    )
    return [_job_view(dict(r), include_source=False) for r in rows]


def _job_view(row: dict[str, Any], *, include_source: bool = True) -> dict[str, Any]:
    out = {
        "id": row["id"],
        "project_id": row["project_id"],
        "state": row["state"],
        "stage": row["stage"],
        "version": row["version"],
        "progress": _progress(row.get("progress_json")),
        "files": db.json_load(row.get("files_json"), []),
        "parsed": db.json_load(row.get("parsed_json"), {}),
        "provenance": db.json_load(row.get("provenance_json"), []),
        "conflicts": db.json_load(row.get("conflicts_json"), []),
        "missing": db.json_load(row.get("missing_json"), {}),
        "validation": db.json_load(row.get("validation_json"), {}),
        "review": db.json_load(row.get("review_json"), {}),
        "semantic": db.json_load(row.get("semantic_json"), {}),
        "decisions": db.json_load(row.get("field_decisions_json"), {}),
        "diff": db.json_load(row.get("diff_json"), {}),
        "security": (db.json_load(row.get("review_json"), {}) or {}).get("security") or {},
        "error": row.get("error"),
        "created_by": row.get("created_by"),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "confirmed_at": row.get("confirmed_at"),
    }
    if include_source:
        source = db.json_load(row.get("source_json"), {})
        out["source"] = {
            "main": source.get("main"),
            "allow_external_transfer": source.get("allow_external_transfer"),
            "provider": source.get("provider"),
            "mode": source.get("mode") or "deterministic",
            "documents": source.get("documents", []),
        }
    return out


def run_job(job_id: str) -> None:
    with _ACTIVE_LOCK:
        if job_id in _ACTIVE_JOBS:
            return
        _ACTIVE_JOBS.add(job_id)
    try:
        row = db.query_one("SELECT * FROM import_spec_jobs WHERE id=?", (job_id,))
        if not row:
            return
        if row["state"] in TERMINAL_STATES:
            return
        project = db.query_one("SELECT * FROM projects WHERE id=?", (row["project_id"],))
        if not project:
            _fail(job_id, "项目不存在")
            return
        try:
            _run_pipeline(dict(row), dict(project))
        except Exception as exc:
            _fail(job_id, f"{type(exc).__name__}: {exc}")
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE_JOBS.discard(job_id)


def _run_pipeline(job: dict[str, Any], project: dict[str, Any]) -> None:
    job_id = job["id"]
    source = db.json_load(job.get("source_json"), {}) or {}
    files: list[dict[str, str]] = source.get("documents") or []
    main_name = source.get("main") or _pick_main(files)["filename"]
    main = next((f for f in files if f["filename"] == main_name), _pick_main(files))
    warnings: list[str] = []

    _set_progress(job_id, state="PARSING", stage="parsing", step_key="file_received",
                  step_state="done", detail=f"主文档：{main_name}", percent=6)
    _new_progress_detail(job_id, "structure", "使用 Markdown AST 解析标题、列表、表格与代码块", 10)
    doc = parse_markdown(main["content"], main_name)
    warnings.extend(doc.get("warnings") or [])
    docs = [doc]
    for f in files:
        suffix = "." + f["filename"].rsplit(".", 1)[-1].lower() if "." in f["filename"] else ""
        if f["filename"] == main_name or suffix not in MARKDOWN_SUFFIXES:
            continue
        try:
            docs.append(parse_markdown(f["content"], f["filename"]))
        except ValueError as exc:
            warnings.append(str(exc))
    _set_progress(job_id, step_key="structure", step_state="done",
                  detail=f"{len(doc.get('sections') or [])} 个章节 / {len(doc.get('tables') or [])} 个表格 / {len(doc.get('code_blocks') or [])} 个代码块",
                  percent=22)
    if _is_cancelled(job_id):
        return

    _set_progress(job_id, state="EXTRACTING", stage="extracting")
    _new_progress_detail(job_id, "explicit_fields", "按章节语义别名提取显式字段", 28)
    candidates: list[Candidate] = []
    for d in docs:
        extracted, extract_warnings = extract_all(d)
        candidates.extend(extracted)
        warnings.extend(extract_warnings)
    for f in files:
        suffix = "." + f["filename"].rsplit(".", 1)[-1].lower() if "." in f["filename"] else ""
        if suffix not in CONFIG_SUFFIXES:
            continue
        try:
            parsed, config_warnings = parse_config_file(f["filename"], f["content"])
            candidates.extend(parsed)
            warnings.extend(config_warnings)
        except ValueError as exc:
            warnings.append(str(exc))
    explicit = [c for c in candidates if c.source_type in {"EXPLICIT", "STRUCTURED"}]
    _set_progress(job_id, step_key="explicit_fields", step_state="done",
                  detail=f"提取 {len(explicit)} 个显式字段候选（共 {len(candidates)} 个来源候选）",
                  percent=42)
    if _is_cancelled(job_id):
        return

    security = scan_security(docs, candidates)

    _set_progress(job_id, state="SEMANTIC_ANALYZING", stage="semantic_analyzing")
    _new_progress_detail(job_id, "harness_semantic", "检查已验证 Harness 与数据传输授权", 48)
    semantic_state: dict[str, Any] = {"status": "skipped", "reason": "未请求 Harness 语义解析"}
    if source.get("allow_external_transfer"):
        if has_sensitive_data(security):
            semantic_state = {
                "status": "blocked", "reason": "文档疑似包含敏感凭据，已阻止向外部 Harness 发送。",
                "blocked_code": "SENSITIVE_DATA_BLOCKED",
            }
            _set_progress(job_id, step_key="harness_semantic", step_state="blocked",
                          detail=semantic_state["reason"], percent=50)
        else:
            semantic_state = semantic.start_semantic(
                project, markdown_text=main["content"], filename=main_name,
                provider=source.get("provider"), allow_external_transfer=True,
                created_by=job.get("created_by"),
            )
            step_state = "running" if semantic_state.get("status") == "queued" else "blocked"
            _set_progress(job_id, step_key="harness_semantic", step_state=step_state,
                          detail=semantic_state.get("reason") or f"任务 {semantic_state.get('task_id')} 已入队",
                          percent=50)
    else:
        # Deterministic mode never requested an external transfer, so nothing is
        # blocked.  Reporting "blocked" made the console show a red "Agent 阻塞"
        # state and advise switching to deterministic mode - which was already on.
        semantic_state = {
            "status": "skipped",
            "reason": "确定性模式：未请求 Harness 语义解析，字段全部来自本地确定性抽取。",
        }
        _set_progress(job_id, step_key="harness_semantic", step_state="skipped",
                      detail=semantic_state["reason"], percent=50)

    merged = _merge_and_validate(
        job, project, candidates, docs, main, warnings, semantic_state, security,
    )
    if _is_cancelled(job_id):
        return
    _persist_merge(job_id, merged, semantic_state=semantic_state, warnings=warnings, source=source)
    stats = (merged.get("review") or {}).get("stats") or {}
    _set_progress(job_id, step_key="merge", step_state="done",
                  detail=f"合并 {stats.get('explicit', 0)} 个显式字段、{stats.get('derived', 0)} 个推导字段、{stats.get('inferred', 0)} 个推断字段",
                  percent=70)
    _set_progress(job_id, step_key="schema", step_state="done",
                  detail=f"结构校验：{stats.get('errors', 0)} 个错误 / {stats.get('warnings', 0)} 个警告",
                  percent=80)
    _set_progress(job_id, step_key="semantic_validation", step_state="done",
                  detail=f"量纲、权重、划分、GPU、预算与停止条件校验完成；{stats.get('preparation', 0)} 项转入研究准备",
                  percent=90)
    _set_progress(job_id, step_key="conflicts", step_state="done",
                  detail=f"发现 {stats.get('conflict', 0)} 个字段冲突",
                  percent=96)
    _set_progress(job_id, state=merged["state"], stage="review_required",
                  step_key="draft", step_state="done",
                  detail=f"生成研究草稿 v{job['version']}，等待用户审核", percent=100)


def _merge_and_validate(
    job: dict[str, Any],
    project: dict[str, Any],
    candidates: list[Candidate],
    docs: list[dict[str, Any]],
    main: dict[str, Any],
    warnings: list[str],
    semantic_state: dict[str, Any],
    security: dict[str, Any],
) -> dict[str, Any]:
    source = db.json_load(job.get("source_json"), {}) or {}
    mode = source.get("mode") or "deterministic"
    evidence_doc = docs[0] if docs else main
    candidates, consistency_issues = check_candidates(candidates, evidence_doc, strict=True)
    research_type = _detect_type(candidates, project)
    decisions = db.json_load(job.get("field_decisions_json"), {}) or {}
    builder = db.json_load(project.get("builder_json"), {}) or {}
    confirmed_fields = set(builder.get("import_confirmed_fields") or [])
    current_protocol = db.json_load(project.get("protocol_json"), {}) or {}
    current_resources = db.json_load(project.get("resources_json"), {}) or {}
    merged = merge_candidates(
        candidates, research_type,
        current_protocol=current_protocol or None,
        current_resources=current_resources or None,
        confirmed_fields=confirmed_fields,
        decisions=decisions,
    )
    protocol = merged["protocol"]
    resources = merged["resources"]
    provenance_rows = _build_provenance(protocol, resources, merged, candidates)
    resolution = resolve_missing(
        protocol, resources, research_type=research_type,
        semantic_status=semantic_state, security=security,
        allow_external_transfer=bool(source.get("allow_external_transfer")),
        provenance={r["field_path"]: r for r in provenance_rows},
    )
    validation = validate_import(
        protocol, resources, research_type,
        preparation_paths=set(resolution["preparation_paths"]),
        confirmation_paths=set(resolution["confirmation_paths"]),
        provenance={r["field_path"]: r for r in provenance_rows},
        conflicts=merged["conflicts"],
    )
    for row in provenance_rows:
        statuses = [
            x["severity"] for x in validation["issues"]
            if x.get("path") == row["field_path"] or x.get("path", "").startswith(row["field_path"] + ".")
        ]
        row["validation_status"] = (
            "error" if "error" in statuses else
            "preparation" if "preparation" in statuses else
            "warning" if "warning" in statuses else
            "valid"
        )
    review = _build_review(protocol, resources, research_type, validation, resolution, merged, security, docs, main, provenance_rows)
    review["consistency"] = consistency_issues
    review["mode"] = mode
    raw_proposal = merge_candidates(candidates, research_type, decisions=decisions)
    diff = diff_protocol(
        normalize_protocol(current_protocol or {}, research_type), raw_proposal["protocol"],
        current_resources=normalize_resources(current_resources or {}, research_type),
        proposed_resources=raw_proposal["resources"],
        confirmed_fields=confirmed_fields,
    )
    state = "REVIEW_REQUIRED"
    if resolution["preparation_tasks"] or not validation["valid"]:
        state = "PARTIAL_SUCCESS"
    if validation["errors"] and resolution["counts"]["missing"]:
        state = "PARTIAL_SUCCESS"
    return {
        "state": state,
        "research_type": research_type,
        "protocol": protocol,
        "resources": resources,
        "conflicts": merged["conflicts"],
        "provenance": provenance_rows,
        "validation": validation,
        "missing": resolution,
        "review": review,
        "warnings": warnings,
        "semantic": semantic_state,
        "security": security,
        "consistency": consistency_issues,
        "diff": diff,
    }


def _detect_type(candidates: list[Candidate], project: dict[str, Any]) -> str:
    for candidate in sorted(candidates, key=lambda c: c.priority):
        if candidate.path == "definition.research_type" and candidate.value in RESEARCH_TYPES:
            return str(candidate.value)
    current = project.get("research_type")
    if current in RESEARCH_TYPES and current != "algorithm_optimization":
        return str(current)
    return "algorithm_optimization"


def _build_provenance(
    protocol: dict[str, Any], resources: dict[str, Any],
    merged: dict[str, Any], candidates: list[Candidate],
) -> list[dict[str, Any]]:
    from .merge import _map_path

    applied: dict[str, Candidate] = {}
    for candidate in merged.get("applied") or []:
        applied[candidate.path] = candidate
        applied.setdefault(_map_path(candidate.path), candidate)
    specialist = merged.get("specialist") or {}
    rows: list[dict[str, Any]] = []
    for spec in FIELD_REGISTRY:
        candidate = (
            applied.get(spec.path)
            or applied.get(_map_path(spec.path))
            or specialist.get(spec.path)
        )
        if candidate is not None:
            rows.append({
                "field_path": spec.path,
                "label": spec.label,
                "group": spec.group,
                "extracted_value": candidate.value,
                "display_value": display_value(candidate.value),
                "source_file": candidate.source_file,
                "source_section": candidate.source_section,
                "source_line_range": list(candidate.source_line_range) if candidate.source_line_range else None,
                "source_text": (candidate.source_text or "")[:2000] or None,
                "extraction_method": candidate.method or candidate.source_type.lower(),
                "source_type": candidate.source_type,
                "confidence_level": candidate.confidence,
                "review_required": candidate.review_required,
                "validation_status": "unknown",
                "notes": candidate.notes,
                "priority": candidate.priority,
            })
            continue
        if spec.path.startswith("resources."):
            value = get_path(resources, spec.path.split(".", 1)[1])
        else:
            value = get_registry_value(protocol, resources, spec.path)
        if not value_missing(value):
            projected = spec.path in PROJECTION_PATHS
            # primary_metric is a projection, but reaching this branch means no
            # candidate supplied it; the value is therefore the template default.
            default_primary = spec.path == "research.evaluation.primary_metric"
            rows.append({
                "field_path": spec.path,
                "label": spec.label,
                "group": spec.group,
                "extracted_value": value,
                "display_value": display_value(value),
                "source_file": None,
                "source_section": None,
                "source_line_range": None,
                "source_text": None,
                "extraction_method": "projection" if (projected and not default_primary) else "default.template",
                "source_type": "DERIVED" if (projected and not default_primary) else "DEFAULT",
                "confidence_level": "high",
                "review_required": False,
                "validation_status": "valid",
                "notes": "由对应协议对象聚合展示（不重复存储）" if (projected and not default_primary) else "系统默认值（非从文档提取）",
                "priority": PRIORITY_DEFAULT,
                "editable": False if (projected and not default_primary) else True,
            })
        else:
            rows.append({
                "field_path": spec.path,
                "label": spec.label,
                "group": spec.group,
                "extracted_value": None,
                "display_value": "—",
                "source_file": None,
                "source_section": None,
                "source_line_range": None,
                "source_text": None,
                "extraction_method": "missing",
                "source_type": "MISSING",
                "confidence_level": "unknown",
                "review_required": not spec.optional,
                "validation_status": "unknown",
                "notes": "原文未提供",
                "priority": PRIORITY_DEFAULT,
            })
    # Per-metric provenance keeps the exact table row / bullet line.
    metric_candidate = applied.get("research.evaluation.metrics") or specialist.get("research.evaluation.metrics")
    if metric_candidate and isinstance(metric_candidate.value, list):
        for i, metric in enumerate(metric_candidate.value):
            if not isinstance(metric, dict):
                continue
            rows.append({
                "field_path": f"research.evaluation.metrics[{i}]",
                "label": f"指标 {i + 1}：{metric.get('display_name') or metric.get('name')}",
                "group": "评估协议",
                "extracted_value": {k: v for k, v in metric.items() if k not in {"source_line_range", "display_name"}},
                "display_value": display_value({k: v for k, v in metric.items() if k not in {"source_line_range", "display_name"}}),
                "source_file": metric_candidate.source_file,
                "source_section": metric_candidate.source_section,
                "source_line_range": metric.get("source_line_range") or (
                    list(metric_candidate.source_line_range) if metric_candidate.source_line_range else None
                ),
                "source_text": metric_candidate.source_text,
                "extraction_method": "section.evaluation.metric_row",
                "source_type": "EXPLICIT",
                "confidence_level": "high",
                "review_required": False,
                "validation_status": "unknown",
                "notes": "",
                "priority": metric_candidate.priority,
            })
    order = {spec.path: i for i, spec in enumerate(FIELD_REGISTRY)}
    rows.sort(key=lambda r: (order.get(r["field_path"], 900), r["field_path"]))
    return rows


def _flatten_doc_headings(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"title": h.get("title"), "level": h.get("level"), "line_range": h.get("line_range")}
        for h in doc.get("headings") or []
    ]


def _build_review(
    protocol: dict[str, Any], resources: dict[str, Any], research_type: str,
    validation: dict[str, Any], resolution: dict[str, Any], merged: dict[str, Any],
    security: dict[str, Any], docs: list[dict[str, Any]], main: dict[str, Any],
    provenance: list[dict[str, Any]],
) -> dict[str, Any]:
    definition = protocol["definition"]
    research = protocol["research"]
    evaluation = research.get("evaluation") or {}
    optimization = research.get("optimization") or {}
    metrics = evaluation.get("metrics") or []
    primary_name = str(optimization.get("primary_metric") or "")
    primary = next((m for m in metrics if m.get("name") == primary_name), None)
    secondary = [m for m in metrics if m is not primary]
    prep = resolution["preparation_tasks"]
    review_required = list(resolution["review_items"])
    for conflict in merged.get("conflicts") or []:
        review_required.append({
            "kind": "conflict", "severity": "high" if conflict.get("protected") else "medium",
            "path": conflict["path"], "label": conflict.get("label") or conflict["path"],
            "message": f"{len(conflict.get('values') or [])} 个来源给出不同值，需要选择保留值。",
            "evidence": "；".join(
                f"{display_value(v.get('value'))} ← {v.get('source_type')}"
                for v in (conflict.get("values") or [])[:4]
            ),
        })
    for item in resolution.get("missing") or []:
        if item["classification"] in {"missing", "user_confirmation_required"}:
            review_required.append({
                "kind": "missing", "severity": "high" if item["classification"] == "missing" else "medium",
                "path": item["path"], "label": item["label"],
                "message": item["reason"], "evidence": item.get("suggestion", ""),
            })
    for issue in validation.get("errors") or []:
        review_required.append({
            "kind": "error", "severity": "high", "path": issue["path"],
            "label": issue["path"].split(".")[-1], "message": issue["message"],
            "evidence": issue.get("suggestion", ""),
        })

    formula = _evaluation_formula(main, primary, secondary)
    feasibility_reasons = []
    if validation["errors"]:
        feasibility_reasons.append(f"{len(validation['errors'])} 个结果语义错误需要修复")
    if prep:
        feasibility_reasons.append(f"{len(prep)} 个资源需要在研究准备阶段构建")
    if resolution["counts"]["user_confirmation_required"]:
        feasibility_reasons.append(f"{resolution['counts']['user_confirmation_required']} 个字段需要用户确认")
    if not (resources.get("harnesses") and any(h.get("enabled") for h in resources["harnesses"])):
        feasibility_reasons.append("未启用 Harness；不影响 CPU 算法研究")
    feasibility = "feasible" if not validation["errors"] and not prep and not resolution["counts"]["user_confirmation_required"] else (
        "not_feasible" if any(x["code"] in {"gpu_required", "metric_scale_mismatch"} for x in validation["errors"]) else "feasible_with_risks"
    )

    stats = {
        "explicit": sum(1 for r in provenance if r["source_type"] == "EXPLICIT"),
        "derived": sum(1 for r in provenance if r["source_type"] == "DERIVED"),
        "inferred": sum(1 for r in provenance if r["source_type"] == "INFERRED"),
        "default": sum(1 for r in provenance if r["source_type"] == "DEFAULT"),
        "missing": sum(1 for r in provenance if r["source_type"] == "MISSING"),
        "conflict": len(merged.get("conflicts") or []),
        "errors": len(validation["errors"]),
        "warnings": len(validation["warnings"]),
        "preparation": len(validation["preparation"]),
        "preparation_tasks": len(prep),
        "fields": len(provenance),
    }
    return {
        "schema": "import_review.v1",
        "generated_at": now_iso(),
        "research_overview": {
            "name": definition.get("name"),
            "research_type": research_type,
            "research_type_label": RESEARCH_TYPES.get(research_type, {}).get("label", research_type),
            "question": definition.get("question"),
            "background": definition.get("background"),
            "objectives": definition.get("objectives") or [],
            "scope": definition.get("scope"),
            "deliverables": definition.get("deliverables") or [],
            "workspace": definition.get("workspace"),
        },
        "evaluation_overview": {
            "primary_metric": primary_name,
            "primary_metric_description": (primary or {}).get("description"),
            "range": (primary or {}).get("range"),
            "unit": (primary or {}).get("unit"),
            "direction": optimization.get("direction"),
            "minimum_improvement": optimization.get("minimum_improvement"),
            "improvement_type": optimization.get("improvement_type"),
            "target_improvement": (research.get("stop_conditions") or {}).get("target_improvement"),
            "mode": evaluation.get("mode"),
            "weights": {m.get("name"): m.get("weight") for m in metrics},
            "secondary_metrics": [
                {"name": m.get("name"), "weight": m.get("weight"), "range": m.get("range")}
                for m in secondary
            ],
            "formula": formula,
            "hard_constraints": evaluation.get("constraints") or [],
            "evaluator": evaluation.get("evaluator") or {},
        },
        "resource_overview": {
            "harnesses": [h for h in resources.get("harnesses") or [] if h.get("enabled")],
            "all_harnesses": resources.get("harnesses") or [],
            "gpu": {
                "budget_mib": resources.get("gpu_budget_mib"),
                "concurrency": resources.get("gpu_concurrency", 0),
                "execution_profile": resources.get("execution_profile"),
            },
            "cpu_cores": resources.get("cpu_budget_cores"),
            "memory_gb": resources.get("memory_budget_gb"),
            "token_budget": resources.get("token_budget"),
            "task_budget": resources.get("task_budget"),
            "experiment_budget": resources.get("experiment_budget"),
            "wall_time_hours": resources.get("wall_time_hours"),
            "preparation_budget": resources.get("preparation_budget"),
            "max_research_branches": resources.get("max_research_branches"),
            "per_experiment_timeout_s": resources.get("per_experiment_timeout_s"),
            "no_progress_threshold": resources.get("no_progress_threshold"),
            "stop_conditions": resources.get("stop_conditions") or [],
        },
        "preparation_plan": prep,
        "review_required": review_required,
        "security": security,
        "feasibility": {"status": feasibility, "reasons": feasibility_reasons},
        "stats": stats,
        "headings": _flatten_doc_headings(main),
    }


def _evaluation_formula(main: dict[str, Any], primary: dict[str, Any] | None, secondary: list[dict[str, Any]]) -> dict[str, Any]:
    raw = main.get("raw") or ""
    explicit = []
    for idx, line in enumerate(raw.splitlines(), start=1):
        value = line.strip()
        if not value or len(value) > 400:
            continue
        if ("公式" in value or "formula" in value.lower() or "=" in value) and any(
            k in value.lower() for k in ("score", "评分", "综合", "quality", "f1", "metric")
        ):
            explicit.append({"text": value, "line_range": [idx, idx]})
    if explicit:
        return {"kind": "explicit", "text": explicit[0]["text"], "line_range": explicit[0]["line_range"], "items": explicit[:5]}
    if primary and secondary:
        terms = " + ".join(
            f"{float(m.get('weight') or 0):g}·{m.get('name')}" for m in secondary
        )
        return {
            "kind": "derived",
            "text": f"{primary.get('name')} = {terms}",
            "line_range": None,
            "note": "原文未给出显式公式；按提取到的分项权重生成展示用公式，需用户确认。",
        }
    return {"kind": "none", "text": "", "line_range": None}


def _persist_merge(
    job_id: str,
    merged: dict[str, Any],
    *,
    semantic_state: dict[str, Any],
    warnings: list[str],
    source: dict[str, Any],
) -> None:
    row = db.query_one("SELECT * FROM import_spec_jobs WHERE id=?", (job_id,))
    if not row:
        return
    if row["state"] == "CANCELLED":
        return
    project = db.query_one("SELECT * FROM projects WHERE id=?", (row["project_id"],))
    current_protocol = normalize_protocol(db.json_load(project.get("protocol_json"), {}) or {}, merged["research_type"])
    current_resources = normalize_resources(db.json_load(project.get("resources_json"), {}) or {}, merged["research_type"])
    diff = merged.get("diff") or diff_protocol(
        current_protocol, merged["protocol"],
        current_resources=current_resources, proposed_resources=merged["resources"],
        confirmed_fields=set((db.json_load(project.get("builder_json"), {}) or {}).get("import_confirmed_fields") or []),
    )
    parsed = {
        "research_type": merged["research_type"],
        "definition": merged["protocol"]["definition"],
        "protocol": merged["protocol"],
        "resources": merged["resources"],
        "warnings": warnings,
        "missing": merged["missing"].get("missing", []),
        "stats": merged["review"].get("stats", {}),
        "consistency": merged.get("consistency") or [],
        "mode": (source or {}).get("mode") or "deterministic",
        "sha256": __import__("hashlib").sha256(
            json.dumps(source.get("documents", []), sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest(),
    }
    now = now_iso()
    with db.tx() as conn:
        conn.execute(
            """UPDATE import_spec_jobs SET state=?, stage=?, parsed_json=?, provenance_json=?, conflicts_json=?,
               missing_json=?, validation_json=?, review_json=?, semantic_json=?, diff_json=?, error=NULL, updated_at=?
               WHERE id=?""",
            (
                merged["state"], "review_required", db.json_dump(parsed), db.json_dump(merged["provenance"]),
                db.json_dump(merged["conflicts"]), db.json_dump(merged["missing"]),
                db.json_dump(merged["validation"]), db.json_dump(merged["review"]),
                db.json_dump(semantic_state), db.json_dump(diff), now, job_id,
            ),
        )
        emit_on(conn, "IMPORT_SPEC_PARSED", project_id=row["project_id"], payload={
            "job_id": job_id, "state": merged["state"],
            "explicit": merged["review"]["stats"].get("explicit", 0),
            "missing": merged["review"]["stats"].get("missing", 0),
            "conflicts": len(merged["conflicts"]),
            "preparation_tasks": len(merged["missing"].get("preparation_tasks") or []),
            "semantic": semantic_state.get("status"),
        })


def _sync_semantic_and_revalidate(row: dict[str, Any]) -> None:
    job_id = row["id"]
    source = db.json_load(row.get("source_json"), {}) or {}
    mode = source.get("mode") or "deterministic"
    semantic_state = semantic.sync_semantic(row)
    if semantic_state.get("status") == "queued":
        queued_at = semantic_state.get("queued_at") or row.get("created_at")
        if _stale_seconds(queued_at) > 900:
            semantic_state.update({
                "status": "blocked",
                "blocked_code": "HARNESS_TIMEOUT",
                "reason": "Agent 解析超过 15 分钟未完成；确定性草稿保留，可重试或改用确定性模式。",
                "fallback": True,
            })
    if semantic_state == (db.json_load(row.get("semantic_json"), {}) or {}):
        return
    candidates = [Candidate(**c) for c in (semantic_state.get("candidates") or []) if isinstance(c, dict)]
    if semantic_state.get("status") == "completed" and candidates:
        job = db.query_one("SELECT * FROM import_spec_jobs WHERE id=?", (job_id,))
        project = db.query_one("SELECT * FROM projects WHERE id=?", (row["project_id"],))
        files = source.get("documents") or []
        main_name = source.get("main") or (files[0]["filename"] if files else "program.md")
        main = next((f for f in files if f["filename"] == main_name), {"filename": main_name, "content": ""})
        doc = parse_markdown(main["content"], main_name)
        docs = [doc]
        security = scan_security(docs, candidates)
        deterministic, warnings = extract_all(doc)
        for f in files:
            suffix = "." + f["filename"].rsplit(".", 1)[-1].lower() if "." in f["filename"] else ""
            if suffix not in CONFIG_SUFFIXES:
                continue
            try:
                parsed, config_warnings = parse_config_file(f["filename"], f["content"])
                deterministic.extend(parsed)
                warnings.extend(config_warnings)
            except ValueError as exc:
                warnings.append(str(exc))
        merged = _merge_and_validate(
            job, project, deterministic + candidates, docs, main, warnings, semantic_state, security,
        )
        _persist_merge(job_id, merged, semantic_state=semantic_state, warnings=warnings, source=source)
        stats = (merged.get("review") or {}).get("stats") or {}
        _set_progress(job_id, step_key="merge", step_state="done",
                      detail=f"语义候选已合并；共 {stats.get('fields', 0)} 个字段", percent=82)
        _set_progress(job_id, step_key="schema", step_state="done",
                      detail=f"结构校验：{stats.get('errors', 0)} 个错误", percent=88)
        _set_progress(job_id, step_key="semantic_validation", step_state="done",
                      detail=f"语义校验完成；{stats.get('preparation', 0)} 项转入研究准备", percent=94)
        _set_progress(job_id, step_key="conflicts", step_state="done",
                      detail=f"发现 {stats.get('conflict', 0)} 个字段冲突", percent=98)
        _set_progress(job_id, state=merged["state"], stage="review_required",
                      step_key="harness_semantic", step_state="done",
                      detail=f"Harness 语义解析完成，新增 {len(candidates)} 个推断候选", percent=100)
    else:
        row["semantic_json"] = db.json_dump(semantic_state)
        next_state = "REVIEW_REQUIRED" if row.get("state") == "SEMANTIC_ANALYZING" else row.get("state")
        if mode == "agent_first" and semantic_state.get("status") in {"blocked", "failed", "invalid"}:
            next_state = row.get("state") if row.get("state") != "SEMANTIC_ANALYZING" else "PARTIAL_SUCCESS"
        with db.tx() as conn:
            conn.execute(
                "UPDATE import_spec_jobs SET state=?, semantic_json=?, updated_at=? WHERE id=?",
                (next_state, db.json_dump(semantic_state), now_iso(), job_id),
            )
        _set_progress(
            job_id, step_key="harness_semantic",
            step_state="done" if semantic_state.get("status") in {"completed", "skipped"} else "blocked",
            detail=semantic_state.get("reason") or semantic_state.get("status"),
        )


def _is_cancelled(job_id: str) -> bool:
    row = db.query_one("SELECT state FROM import_spec_jobs WHERE id=?", (job_id,))
    return bool(row and row["state"] == "CANCELLED")


def _fail(job_id: str, message: str) -> None:
    with db.tx() as conn:
        conn.execute(
            "UPDATE import_spec_jobs SET state='FAILED', error=?, updated_at=? WHERE id=?",
            (message[:4000], now_iso(), job_id),
        )
        row = conn.execute("SELECT project_id FROM import_spec_jobs WHERE id=?", (job_id,)).fetchone()
        if row:
            emit_on(conn, "IMPORT_SPEC_FAILED", project_id=row["project_id"], severity="error", payload={
                "job_id": job_id, "error": message[:1000],
            })
    job = db.query_one("SELECT progress_json FROM import_spec_jobs WHERE id=?", (job_id,))
    if job:
        progress = _progress(job["progress_json"])
        running = next((s for s in progress["steps"] if s.get("state") == "running"), None)
        if running:
            running["state"] = "failed"
            running["detail"] = message[:500]
        progress["updated_at"] = now_iso()
        with db.tx() as conn:
            conn.execute(
                "UPDATE import_spec_jobs SET progress_json=? WHERE id=?",
                (db.json_dump(progress), job_id),
            )


def cancel_job(project_id: str, job_id: str, actor: str | None = None) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM import_spec_jobs WHERE id=? AND project_id=?", (job_id, project_id))
    if not row:
        raise KeyError("import job not found")
    if row["state"] in TERMINAL_STATES:
        raise ValueError(f"任务已处于终态：{row['state']}")
    with db.tx() as conn:
        conn.execute(
            "UPDATE import_spec_jobs SET state='CANCELLED', error=?, updated_at=? WHERE id=?",
            ("用户取消解析任务", now_iso(), job_id),
        )
        emit_on(conn, "IMPORT_SPEC_CANCELLED", project_id=project_id, payload={"job_id": job_id, "by": actor})
    return get_job(job_id, sync=False) or {}


def patch_decisions(
    project_id: str, job_id: str, decisions: list[dict[str, Any]], actor: str | None = None,
) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM import_spec_jobs WHERE id=? AND project_id=?", (job_id, project_id))
    if not row:
        raise KeyError("import job not found")
    if row["state"] in {"CONFIRMED", "CANCELLED", "FAILED"}:
        raise ValueError(f"任务已处于终态：{row['state']}")
    current = db.json_load(row.get("field_decisions_json"), {}) or {}
    for item in decisions:
        path = str(item.get("path") or "").strip()
        action = str(item.get("action") or "").strip()
        if not path or action not in {"accept", "reject", "reset", "edit"}:
            continue
        if action == "reset":
            current.pop(path, None)
            continue
        record = {"action": action, "at": now_iso(), "by": actor}
        if action in {"accept", "edit"}:
            record["value"] = item.get("value")
        current[path] = record
    with db.tx() as conn:
        conn.execute(
            "UPDATE import_spec_jobs SET field_decisions_json=?, updated_at=? WHERE id=?",
            (db.json_dump(current), now_iso(), job_id),
        )
        emit_on(conn, "IMPORT_SPEC_FIELD_REVIEWED", project_id=project_id, payload={
            "job_id": job_id, "decisions": decisions,
        })
    # Recompute from the stored candidates without re-parsing.
    _recompute(project_id, job_id)
    return get_job(job_id, sync=False) or {}


def _recompute(project_id: str, job_id: str) -> None:
    row = db.query_one("SELECT * FROM import_spec_jobs WHERE id=?", (job_id,))
    project = db.query_one("SELECT * FROM projects WHERE id=?", (project_id,))
    source = db.json_load(row.get("source_json"), {}) or {}
    files = source.get("documents") or []
    main_name = source.get("main") or (files[0]["filename"] if files else "program.md")
    main = next((f for f in files if f["filename"] == main_name), {"filename": main_name, "content": ""})
    doc = parse_markdown(main["content"], main_name)
    docs = [doc]
    security = scan_security(docs, [])
    candidates, warnings = extract_all(doc)
    for f in files:
        suffix = "." + f["filename"].rsplit(".", 1)[-1].lower() if "." in f["filename"] else ""
        if suffix in CONFIG_SUFFIXES:
            try:
                parsed, config_warnings = parse_config_file(f["filename"], f["content"])
                candidates.extend(parsed)
                warnings.extend(config_warnings)
            except ValueError as exc:
                warnings.append(str(exc))
    semantic_state = db.json_load(row.get("semantic_json"), {}) or {}
    if semantic_state.get("status") == "completed":
        candidates.extend(Candidate(**c) for c in semantic_state.get("candidates") or [] if isinstance(c, dict))
    merged = _merge_and_validate(row, project, candidates, docs, main, warnings, semantic_state, security)
    _persist_merge(job_id, merged, semantic_state=semantic_state, warnings=warnings, source=source)


def retry_semantic(
    project_id: str, job_id: str, *, allow_external_transfer: bool, provider: str | None,
    actor: str | None = None,
) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM import_spec_jobs WHERE id=? AND project_id=?", (job_id, project_id))
    if not row:
        raise KeyError("import job not found")
    if row["state"] in {"CONFIRMED", "CANCELLED"}:
        raise ValueError(f"任务已处于终态：{row['state']}")
    project = db.query_one("SELECT * FROM projects WHERE id=?", (project_id,))
    source = db.json_load(row.get("source_json"), {}) or {}
    files = source.get("documents") or []
    main_name = source.get("main") or (files[0]["filename"] if files else "program.md")
    main = next((f for f in files if f["filename"] == main_name), {"filename": main_name, "content": ""})
    doc = parse_markdown(main["content"], main_name)
    candidates, _warnings = extract_all(doc)
    security = scan_security([doc], candidates)
    source["allow_external_transfer"] = bool(allow_external_transfer)
    source["provider"] = provider
    if not allow_external_transfer:
        semantic_state = {
            "status": "blocked", "reason": "未授权向外部 Harness 发送研究文档。",
            "blocked_code": "DATA_TRANSFER_NOT_AUTHORIZED",
        }
    elif has_sensitive_data(security):
        semantic_state = {
            "status": "blocked", "reason": "文档疑似包含敏感凭据，已阻止向外部 Harness 发送。",
            "blocked_code": "SENSITIVE_DATA_BLOCKED",
        }
    else:
        semantic_state = semantic.start_semantic(
            project, markdown_text=main["content"], filename=main_name,
            provider=provider, allow_external_transfer=True, created_by=actor,
        )
    with db.tx() as conn:
        next_state = "SEMANTIC_ANALYZING" if semantic_state.get("status") == "queued" else row["state"]
        conn.execute(
            "UPDATE import_spec_jobs SET state=?, semantic_json=?, source_json=?, updated_at=? WHERE id=?",
            (next_state, db.json_dump(semantic_state), db.json_dump(source), now_iso(), job_id),
        )
        emit_on(conn, "IMPORT_SPEC_SEMANTIC_REQUESTED", project_id=project_id, payload={
            "job_id": job_id, "status": semantic_state.get("status"),
            "provider": semantic_state.get("provider"), "task_id": semantic_state.get("task_id"),
        })
    _set_progress(job_id, step_key="harness_semantic",
                  step_state="running" if semantic_state.get("status") == "queued" else "blocked",
                  detail=semantic_state.get("reason") or "语义解析任务已入队",
                  percent=60)
    return get_job(job_id, sync=False) or {}


def confirm_job(project: dict[str, Any], job_id: str, *, actor: str | None = None) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM import_spec_jobs WHERE id=? AND project_id=?", (job_id, project["id"]))
    if not row:
        raise KeyError("import job not found")
    if row["state"] not in {"REVIEW_REQUIRED", "PARTIAL_SUCCESS"}:
        raise ValueError(f"当前状态不允许确认：{row['state']}")
    if project.get("protocol_frozen_at"):
        raise PermissionError("研究协议已冻结；重新导入不能直接修改冻结协议，请创建新项目或新协议版本")
    source = db.json_load(row.get("source_json"), {}) or {}
    semantic_state = db.json_load(row.get("semantic_json"), {}) or {}
    if source.get("mode") == "agent_first":
        status = semantic_state.get("status")
        if status == "queued":
            raise ValueError("Agent 仍在解析研究协议；请等待完成后再确认。")
        if status != "completed":
            raise ValueError(
                "Agent-first 导入没有可用的 Agent 结果；请重试语义解析，"
                "或改用确定性模式重新导入。"
            )
    validation = db.json_load(row.get("validation_json"), {}) or {}
    scientific_errors = [
        issue for issue in (validation.get("errors") or [])
        if is_scientific_field(str(issue.get("path") or ""))
    ]
    if scientific_errors:
        detail = "；".join(
            f"{issue.get('path')}: {issue.get('message')}"
            for issue in scientific_errors[:6]
        )
        raise ValueError(f"科学字段门禁未通过：{detail}")
    parsed = db.json_load(row.get("parsed_json"), {}) or {}
    protocol = normalize_protocol(parsed.get("protocol") or {}, parsed.get("research_type") or project.get("research_type") or "algorithm_optimization")
    resources = normalize_resources(parsed.get("resources") or {}, parsed.get("research_type") or protocol.get("research_type") or "algorithm_optimization")
    research_type = parsed.get("research_type") or protocol.get("research_type") or "algorithm_optimization"
    provenance = db.json_load(row.get("provenance_json"), []) or []
    confirmed_fields = sorted({
        p["field_path"] for p in provenance
        if p.get("source_type") in {"EXPLICIT", "DERIVED", "INFERRED"} and p.get("source_line_range")
    })
    name = str(protocol["definition"].get("name") or project.get("name") or "导入的研究项目")[:120]
    builder = db.json_load(project.get("builder_json"), {}) or {}
    builder.update({
        "mode": "import",
        "step": 2,
        "import_job_id": job_id,
        "import_version": row["version"],
        "import_confirmed_fields": confirmed_fields,
        "updated_at": now_iso(),
    })
    builder.setdefault("interactions", []).append({
        "at": now_iso(), "kind": "spec_import_confirm", "job_id": job_id,
        "files": [f.get("filename") for f in db.json_load(row.get("files_json"), []) or []],
        "stats": (db.json_load(row.get("review_json"), {}) or {}).get("stats", {}),
    })
    now = now_iso()
    from ..lifecycle import advance_to

    with db.tx() as conn:
        conn.execute(
            "UPDATE projects SET name=?, research_type=?, protocol_json=?, resources_json=?, builder_json=?, updated_at=? WHERE id=?",
            (name, research_type, db.json_dump(protocol), db.json_dump(resources), db.json_dump(builder), now, project["id"]),
        )
        source = db.json_load(row.get("source_json"), {}) or {}
        from .. import documents

        for f in source.get("documents") or []:
            documents.save_document_version(
                conn, project["id"], f"source/{f['filename']}", f["content"],
                source="import", created_by=actor,
            )
        review = db.json_load(row.get("review_json"), {}) or {}
        import_report = {
            "schema": "import_report.v1",
            "job_id": job_id,
            "version": row["version"],
            "confirmed_at": now,
            "confirmed_by": actor,
            "files": db.json_load(row.get("files_json"), []) or [],
            "research_type": research_type,
            "semantic": db.json_load(row.get("semantic_json"), {}) or {},
            "validation": db.json_load(row.get("validation_json"), {}) or {},
            "missing": db.json_load(row.get("missing_json"), {}) or {},
            "conflicts": db.json_load(row.get("conflicts_json"), []) or [],
            "security": review.get("security") or {},
            "feasibility": review.get("feasibility") or {},
            "stats": review.get("stats") or {},
            "consistency": review.get("consistency") or [],
            "protocol_hash": protocol_hash(protocol, resources),
        }
        documents.save_document_version(conn, project["id"], "import_report.json",
                                        json.dumps(import_report, ensure_ascii=False, indent=2),
                                        source="import", created_by=actor)
        documents.save_document_version(conn, project["id"], "field_provenance.json",
                                        json.dumps({"schema": "field_provenance.v1", "fields": provenance},
                                                   ensure_ascii=False, indent=2),
                                        source="import", created_by=actor)
        conn.execute(
            "UPDATE import_spec_jobs SET state='CONFIRMED', stage='confirmed', confirmed_at=?, updated_at=? WHERE id=?",
            (now, now, job_id),
        )
        try:
            advance_to(conn, project["id"], "DESIGNING", phase="import_confirmed", reason="spec import confirmed")
        except ValueError:
            pass
        emit_on(conn, "IMPORT_SPEC_CONFIRMED", project_id=project["id"], payload={
            "job_id": job_id, "version": row["version"], "research_type": research_type,
            "fields": len(provenance), "confirmed_fields": len(confirmed_fields),
            "protocol_hash": protocol_hash(protocol, resources),
        })
        parsed["protocol"] = protocol
        parsed["resources"] = resources
        conn.execute("UPDATE import_spec_jobs SET parsed_json=? WHERE id=?", (db.json_dump(parsed), job_id))
    documents.write_generated_documents(
        db.query_one("SELECT * FROM projects WHERE id=?", (project["id"],)),
        source="import_confirmed", created_by=actor,
    )
    return get_job(job_id, sync=False) or {}


def export_job(job_id: str, fmt: str = "json") -> tuple[str, str]:
    row = db.query_one("SELECT * FROM import_spec_jobs WHERE id=?", (job_id,))
    if not row:
        raise KeyError("import job not found")
    parsed = db.json_load(row.get("parsed_json"), {}) or {}
    payload = {
        "schema": "research_spec_import.v1",
        "job_id": job_id,
        "version": row["version"],
        "research_type": parsed.get("research_type"),
        "protocol": parsed.get("protocol"),
        "resources": parsed.get("resources"),
        "provenance": db.json_load(row.get("provenance_json"), []),
        "validation": db.json_load(row.get("validation_json"), {}),
        "missing": db.json_load(row.get("missing_json"), {}),
    }
    if fmt.lower() in {"yaml", "yml"}:
        return yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, width=120), "application/x-yaml"
    return json.dumps(payload, ensure_ascii=False, indent=2), "application/json"

