"""Generated research artifacts with explicit versioning and DB consistency.

Structured documents (research.yaml, evaluation_spec.yaml, dataset_manifest.json,
resource_budget.yaml) are two-way: saving an edited document parses it and updates
the project protocol in the same transaction, then regenerates all canonical
documents.  Narrative documents are versioned snapshots and are never parsed as
configuration.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

import yaml

from .. import db
from ..config import new_id, now_iso
from ..events import emit_on
from .schema import DOC_TYPES, normalize_protocol, normalize_resources, protocol_hash

STRUCTURED_DOCS = {"research.yaml", "evaluation_spec.yaml", "dataset_manifest.json", "resource_budget.yaml"}
CANONICAL_DOCS = DOC_TYPES

TITLES = {
    "research.yaml": "research.yaml",
    "program.md": "program.md",
    "research_plan.md": "research_plan.md",
    "evaluation_spec.yaml": "evaluation_spec.yaml",
    "dataset_manifest.json": "dataset_manifest.json",
    "baseline_spec.md": "baseline_spec.md",
    "resource_budget.yaml": "resource_budget.yaml",
    "research_risks.md": "research_risks.md",
    "preflight_report.json": "preflight_report.json",
}


def _yaml(value: Any) -> str:
    return yaml.safe_dump(value, allow_unicode=True, sort_keys=False, width=120)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _project_context(project: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    research_type = project.get("research_type") or "algorithm_optimization"
    protocol = normalize_protocol(db.json_load(project.get("protocol_json"), {}), research_type)
    resources = normalize_resources(db.json_load(project.get("resources_json"), {}), research_type)
    builder = db.json_load(project.get("builder_json"), {})
    return protocol, resources, builder


def _metric_table(protocol: dict[str, Any]) -> str:
    metrics = ((protocol.get("research") or {}).get("evaluation") or {}).get("metrics") or []
    lines = ["| Metric | Role | Direction | Range | Unit | Weight | Min Improvement | Hard Constraint | Statistics |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for m in metrics:
        lines.append(
            f"| {m.get('name')} | {m.get('role')} | {m.get('direction')} | "
            f"{m.get('range')} | {m.get('unit') or '—'} | {m.get('weight')} | "
            f"{m.get('minimum_improvement')} ({m.get('improvement_type')}) | "
            f"{'yes' if m.get('hard_constraint') else 'no'} | {m.get('statistical_method')} |"
        )
    return "\n".join(lines)


def generate_documents(project: dict[str, Any], preflight: dict[str, Any] | None = None) -> dict[str, dict[str, str]]:
    protocol, resources, builder = _project_context(project)
    definition = protocol.get("definition") or {}
    research = protocol.get("research") or {}
    evaluation = research.get("evaluation") or {}
    optimization = research.get("optimization") or {}
    dataset = research.get("dataset") or {}
    baseline = research.get("baseline") or {}
    provenance = protocol.get("provenance") or {}
    prepared_baseline = db.json_load(project.get("baseline_json"), {})
    name = project.get("name") or definition.get("name") or "Untitled Research"
    h = protocol_hash(protocol, resources)

    research_yaml = _yaml({
        "schema_version": protocol.get("schema_version"),
        "name": name,
        "research_type": project.get("research_type"),
        "definition": definition,
        "research": research,
        "resources": resources,
        "provenance": provenance,
    })

    program = f"""# Program: {name}

## Objective
{chr(10).join(f"- {x}" for x in (definition.get("objectives") or [])) or "- (not specified)"}

## Research Question
{definition.get("question") or "(not specified)"}

## Background
{definition.get("background") or "(not specified)"}

## Hypotheses
{chr(10).join(f"- {h0.get('statement')} (falsification: {h0.get('falsification') or 'not specified'})" for h0 in (research.get("hypotheses") or [])) or "- (to be defined)"}

## Research Routes
{chr(10).join(f"- {r.get('name')}: {r.get('description')}" for r in (research.get("routes") or [])) or "- (to be defined)"}

## Dataset
{_yaml(dataset).strip()}

## Baseline
{_yaml(baseline).strip()}

## Evaluation
{_yaml({
    "evaluator": evaluation.get("evaluator"),
    "mode": evaluation.get("mode"),
    "metrics": evaluation.get("metrics"),
    "validation": evaluation.get("validation"),
    "holdout": evaluation.get("holdout"),
    "optimization": optimization,
    "constraints": evaluation.get("constraints"),
}).strip()}

## Constraints
{chr(10).join(f"- {c.get('metric')} {c.get('op')} {c.get('value')}" for c in (evaluation.get("constraints") or [])) or "- none declared"}

## Rules
- Candidates may not modify the evaluator, read holdout labels, expand permissions or write result files.
- Every result is recorded, including negative results. Do not report self-scored numbers.
- Research Agent and preparation Agent are context-isolated. The holdout is evaluated once by the trusted finalizer.
- All measurements must be produced by the frozen evaluation command on this host.
- Stop conditions: {", ".join(resources.get("stop_conditions") or [])}.

## Stop Conditions
{chr(10).join(f"- {s}" for s in (resources.get("stop_conditions") or []))}

## Deliverables
{chr(10).join(f"- {d}" for d in (definition.get("deliverables") or [])) or "- research report"}
"""

    plan_text = f"""# Research Plan — {name}

## Understanding
{provenance.get("understanding") or definition.get("background") or "—"}

## Feasibility
- status: `{(provenance.get("feasibility") or {}).get("status", "unknown")}`
{(chr(10).join(f"- {x}" for x in ((provenance.get("feasibility") or {}).get("reasons") or [])) or "- 未记录")}

## Gaps
{(chr(10).join(f"- {x}" for x in (provenance.get("gaps") or [])) or "- 未记录")}

## Planned Routes
{(chr(10).join(f"### {r.get('name')}{chr(10)}{r.get('description')}{chr(10)}Risk: {r.get('risk') or '—'}" for r in (research.get("routes") or [])) or "—")}

## Dataset
- name: {dataset.get("name") or "—"}
- kind: {dataset.get("kind") or "—"}
- split: {dataset.get("split") or "—"}
- sha256: {dataset.get("sha256") or "—"}

## Baseline
- name: {baseline.get("name") or "—"}
- kind: {baseline.get("kind") or "—"}
- ref: {baseline.get("ref") or "—"}

## Evaluation
- evaluator: {(evaluation.get("evaluator") or {}).get("kind")}
- mode: {evaluation.get("mode")}
- primary metric: {optimization.get("primary_metric")}
- minimum improvement: {optimization.get("minimum_improvement")} ({optimization.get("improvement_type")})

{_metric_table(protocol)}

## Assumptions
{(chr(10).join(f"- {x}" for x in (research.get("assumptions") or [])) or "- 未记录")}

## Uncertainties
{(chr(10).join(f"- {x}" for x in (research.get("uncertainties") or [])) or "- 未记录")}
"""

    eval_spec = _yaml({
        "schema_version": "evaluation_spec.v1",
        "research_type": project.get("research_type"),
        "primary_metric": optimization.get("primary_metric"),
        "direction": optimization.get("direction"),
        "minimum_improvement": optimization.get("minimum_improvement"),
        "improvement_type": optimization.get("improvement_type"),
        "evaluation": evaluation,
        "permissions": research.get("permissions"),
        "protocol_hash": h,
    })

    dataset_manifest = json.dumps({
        "schema": "dataset_manifest.v1",
        "project_id": project["id"],
        "dataset": dataset,
        "evaluator_profile": (evaluation.get("evaluator") or {}).get("profile"),
        "generated_at": now_iso(),
        "consistency": {
            "protocol_hash": h,
            "source": "protocol_json",
            "note": "修改本文件会同步回数据库；预检会重新校验 SHA-256。",
        },
    }, ensure_ascii=False, indent=2)

    baseline_md = f"""# Baseline Spec — {name}

## Baseline
- name: {baseline.get("name") or "—"}
- kind: {baseline.get("kind") or "—"}
- ref: {baseline.get("ref") or "—"}
- description: {baseline.get("description") or "—"}

## Execution Contract
{("```\\n" + str(baseline.get("command")) + "\\n```") if baseline.get("command") else "Built-in evaluator baseline; executed by the trusted runner."}

## Measurement Protocol
- Split: dev (holdout is protected and evaluated once by the finalizer)
- Seeds: {", ".join(str(s) for s in ((evaluation.get("validation") or {}).get("seeds") or []))}
- Statistical method: {(evaluation.get("validation") or {}).get("method")}
- The baseline must be measured before the candidate loop starts.

## Constraints
{(chr(10).join(f"- {c.get('metric')} {c.get('op')} {c.get('value')}" for c in (evaluation.get("constraints") or [])) or "- none declared")}

## Prepared Evidence
{_json_block(prepared_baseline)}
"""

    resources_yaml = _yaml(resources)

    risks_md = f"""# Research Risks — {name}

## Declared Risks
| Risk | Impact | Mitigation |
| --- | --- | --- |
{(chr(10).join(f"| {r.get('risk')} | {r.get('impact') or '—'} | {r.get('mitigation') or '—'} |" for r in (research.get("risks") or [])) or "| 未记录 | — | — |")}

## Assumptions
{(chr(10).join(f"- {x}" for x in (research.get("assumptions") or [])) or "- 未记录")}

## Uncertainties
{(chr(10).join(f"- {x}" for x in (research.get("uncertainties") or [])) or "- 未记录")}

## Platform Constraints
- Single GPU RTX 5060 Ti 8GB; GPU work is globally serialized and reserves 1GiB.
- No Docker/WSL; arbitrary candidate code execution is disabled by default.
- Harness capabilities are used only when verified; unverified capabilities stay blocked.
- Never read holdout labels, modify the evaluator, or expand permissions.
"""

    preflight_doc = json.dumps(
        preflight or db.json_load(project.get("preflight_json"), {}) or {"status": "not_run"},
        ensure_ascii=False, indent=2,
    )

    return {
        "research.yaml": {"title": TITLES["research.yaml"], "content": research_yaml},
        "program.md": {"title": TITLES["program.md"], "content": program},
        "research_plan.md": {"title": TITLES["research_plan.md"], "content": plan_text},
        "evaluation_spec.yaml": {"title": TITLES["evaluation_spec.yaml"], "content": eval_spec},
        "dataset_manifest.json": {"title": TITLES["dataset_manifest.json"], "content": dataset_manifest},
        "baseline_spec.md": {"title": TITLES["baseline_spec.md"], "content": baseline_md},
        "resource_budget.yaml": {"title": TITLES["resource_budget.yaml"], "content": resources_yaml},
        "research_risks.md": {"title": TITLES["research_risks.md"], "content": risks_md},
        "preflight_report.json": {"title": TITLES["preflight_report.json"], "content": preflight_doc},
    }


def _json_block(value: Any) -> str:
    if not value:
        return "（尚未执行）"
    return "```json\n" + json.dumps(value, ensure_ascii=False, indent=2)[:12000] + "\n```"


def latest_document(pid: str, doc_type: str) -> dict[str, Any] | None:
    return db.query_one(
        "SELECT * FROM project_documents WHERE project_id=? AND doc_type=? ORDER BY version DESC LIMIT 1",
        (pid, doc_type),
    )


def list_documents(pid: str, latest_only: bool = True) -> list[dict[str, Any]]:
    if latest_only:
        rows = db.query(
            """SELECT d.* FROM project_documents d
               JOIN (SELECT doc_type, MAX(version) AS v FROM project_documents WHERE project_id=? GROUP BY doc_type) x
                 ON x.doc_type=d.doc_type AND x.v=d.version
               WHERE d.project_id=? ORDER BY d.doc_type""",
            (pid, pid),
        )
    else:
        rows = db.query("SELECT * FROM project_documents WHERE project_id=? ORDER BY doc_type, version DESC", (pid,))
    return rows


def document_versions(pid: str, doc_type: str) -> list[dict[str, Any]]:
    return db.query(
        "SELECT id,doc_type,title,version,state,sha256,source,created_by,created_at,updated_at "
        "FROM project_documents WHERE project_id=? AND doc_type=? ORDER BY version DESC",
        (pid, doc_type),
    )


def save_document_version(
    conn: Any,
    project_id: str,
    doc_type: str,
    content: str,
    *,
    source: str = "generated",
    created_by: str | None = None,
    state: str = "draft",
) -> dict[str, Any] | None:
    content = content or ""
    sha = _sha(content)
    latest = conn.execute(
        "SELECT * FROM project_documents WHERE project_id=? AND doc_type=? ORDER BY version DESC LIMIT 1",
        (project_id, doc_type),
    ).fetchone()
    if latest and latest["sha256"] == sha and latest["content"] == content:
        return None
    version = (latest["version"] + 1) if latest else 1
    doc_id = new_id("doc")
    now = now_iso()
    conn.execute(
        """INSERT INTO project_documents(id,project_id,doc_type,title,content,version,state,sha256,source,created_by,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (doc_id, project_id, doc_type, TITLES.get(doc_type, doc_type), content, version, state, sha, source, created_by, now, now),
    )
    return {"id": doc_id, "doc_type": doc_type, "version": version, "sha256": sha, "content": content}


def write_generated_documents(
    project: dict[str, Any],
    *,
    doc_types: list[str] | None = None,
    source: str = "generated",
    created_by: str | None = None,
    preflight: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    docs = generate_documents(project, preflight)
    wanted = doc_types or CANONICAL_DOCS
    written = []
    with db.tx() as conn:
        for doc_type in wanted:
            doc = docs.get(doc_type)
            if not doc:
                continue
            row = save_document_version(
                conn, project["id"], doc_type, doc["content"],
                source=source, created_by=created_by, state="frozen" if project.get("protocol_frozen_at") else "draft",
            )
            if row:
                written.append(row)
        if written:
            emit_on(conn, "RESEARCH_DOCUMENTS_GENERATED", project_id=project["id"], payload={
                "documents": [x["doc_type"] for x in written],
                "versions": {x["doc_type"]: x["version"] for x in written},
            })
    return written


def _parse_structured(doc_type: str, content: str) -> dict[str, Any]:
    if doc_type == "research.yaml":
        data = yaml.safe_load(content)
        if not isinstance(data, dict):
            raise ValueError("research.yaml 必须是 YAML 对象")
        return data
    if doc_type == "evaluation_spec.yaml":
        data = yaml.safe_load(content)
        if not isinstance(data, dict):
            raise ValueError("evaluation_spec.yaml 必须是 YAML 对象")
        return data
    if doc_type == "dataset_manifest.json":
        data = json.loads(content)
        if not isinstance(data, dict):
            raise ValueError("dataset_manifest.json 必须是 JSON 对象")
        return data
    if doc_type == "resource_budget.yaml":
        data = yaml.safe_load(content)
        if not isinstance(data, dict):
            raise ValueError("resource_budget.yaml 必须是 YAML 对象")
        return data
    raise ValueError(f"{doc_type} 不是结构化配置")


def sync_document(project: dict[str, Any], doc_type: str, content: str, *, created_by: str | None = None) -> dict[str, Any]:
    """Save an edited structured document, sync it to DB, regenerate artifacts."""
    if doc_type not in STRUCTURED_DOCS:
        raise ValueError("只有结构化配置文档支持同步")
    if project.get("protocol_frozen_at"):
        raise PermissionError("协议已冻结，文档只读；请新建项目或分支")
    data = _parse_structured(doc_type, content)
    research_type = project.get("research_type") or "algorithm_optimization"
    protocol = normalize_protocol(db.json_load(project.get("protocol_json"), {}), research_type)
    resources = normalize_resources(db.json_load(project.get("resources_json"), {}), research_type)
    if doc_type == "research.yaml":
        if data.get("research_type") and data["research_type"] != research_type:
            raise ValueError("不能在文档中更改研究类型；请在创建向导中修改")
        for key in ("definition", "research"):
            if isinstance(data.get(key), dict):
                protocol[key] = {**(protocol.get(key) or {}), **data[key]}
        if isinstance(data.get("resources"), dict):
            resources = {**resources, **data["resources"]}
        if isinstance(data.get("provenance"), dict):
            protocol["provenance"] = data["provenance"]
    elif doc_type == "evaluation_spec.yaml":
        if isinstance(data.get("evaluation"), dict):
            for key, val in data["evaluation"].items():
                protocol["research"]["evaluation"][key] = val
        optimization = protocol["research"].setdefault("optimization", {})
        for key in ("primary_metric", "direction", "minimum_improvement", "improvement_type"):
            if data.get(key) is not None:
                optimization[key] = data[key]
        if isinstance(data.get("permissions"), dict):
            protocol["research"]["permissions"] = data["permissions"]
    elif doc_type == "dataset_manifest.json":
        if isinstance(data.get("dataset"), dict):
            protocol["research"]["dataset"] = {**protocol["research"]["dataset"], **data["dataset"]}
        elif isinstance(data.get("name"), str):
            protocol["research"]["dataset"] = {**protocol["research"]["dataset"], **data}
    elif doc_type == "resource_budget.yaml":
        resources = {**resources, **{k: v for k, v in data.items() if k in resources or k in {"harness_harnesses", "harnesses"}}}
    protocol = normalize_protocol(protocol, research_type)
    resources = normalize_resources(resources, research_type)
    now = now_iso()
    with db.tx() as conn:
        conn.execute(
            "UPDATE projects SET protocol_json=?, resources_json=?, updated_at=? WHERE id=?",
            (db.json_dump(protocol), db.json_dump(resources), now, project["id"]),
        )
        save_document_version(conn, project["id"], doc_type, content, source="user", created_by=created_by)
        emit_on(conn, "RESEARCH_DOCUMENT_SYNCED", project_id=project["id"], payload={
            "doc_type": doc_type, "protocol_hash": protocol_hash(protocol, resources),
        })
    refreshed = db.query_one("SELECT * FROM projects WHERE id=?", (project["id"],))
    write_generated_documents(refreshed, source="sync", created_by=created_by)
    return {
        "doc_type": doc_type,
        "protocol": protocol,
        "resources": resources,
        "documents": list_documents(project["id"]),
    }


def save_narrative_document(project: dict[str, Any], doc_type: str, content: str, *, created_by: str | None = None) -> dict[str, Any]:
    if project.get("protocol_frozen_at"):
        raise PermissionError("协议已冻结，文档只读；请新建项目或分支")
    if doc_type in STRUCTURED_DOCS or doc_type not in CANONICAL_DOCS:
        raise ValueError("该文档不支持自由编辑")
    with db.tx() as conn:
        row = save_document_version(conn, project["id"], doc_type, content, source="user", created_by=created_by)
        emit_on(conn, "RESEARCH_DOCUMENT_EDITED", project_id=project["id"], payload={"doc_type": doc_type})
    return {"saved": row, "documents": list_documents(project["id"])}


def documents_for_ui(pid: str) -> dict[str, Any]:
    docs = list_documents(pid)
    return {
        "documents": [
            {
                "doc_type": d["doc_type"],
                "title": d["title"],
                "version": d["version"],
                "sha256": d["sha256"],
                "source": d["source"],
                "state": d["state"],
                "updated_at": d["updated_at"],
                "structured": d["doc_type"] in STRUCTURED_DOCS,
                "content": d["content"],
            }
            for d in docs
        ],
        "canonical": CANONICAL_DOCS,
        "structured": sorted(STRUCTURED_DOCS),
    }