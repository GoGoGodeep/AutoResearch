"""Import parsers for program.md / research.yaml / evaluation_spec.yaml.

Parsing is deliberately conservative: unknown sections are preserved as source
documents, facts are never inferred from silence, and conflicts are surfaced
instead of silently overwritten.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import yaml

from ..config import ROOT, get_settings
from .schema import (
    default_protocol,
    default_resources,
    normalize_protocol,
    normalize_resources,
)
from .types import RESEARCH_TYPES

MAX_FILE_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024
SUPPORTED_SUFFIXES = {".md", ".markdown", ".yaml", ".yml", ".json", ".txt"}

HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$", re.MULTILINE)
FENCE_RE = re.compile(r"```(?:yaml|yml|json)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)

SECTION_ALIASES = {
    "objective": "objectives", "objectives": "objectives", "goal": "objectives", "goals": "objectives",
    "研究目标": "objectives", "目标": "objectives",
    "question": "question", "research question": "question", "研究问题": "question", "问题": "question",
    "background": "background", "context": "background", "研究背景": "background", "背景": "background",
    "dataset": "dataset", "data": "dataset", "数据集": "dataset", "数据": "dataset",
    "baseline": "baseline", "基线与对照": "baseline", "基线": "baseline",
    "evaluation": "evaluation", "evaluator": "evaluation", "metrics": "evaluation",
    "评估": "evaluation", "评估协议": "evaluation", "指标": "evaluation",
    "constraint": "constraints", "constraints": "constraints", "约束": "constraints",
    "hypothesis": "hypotheses", "hypotheses": "hypotheses", "假设": "hypotheses",
    "method": "routes", "approach": "routes", "route": "routes", "routes": "routes",
    "方法": "routes", "路线": "routes", "研究路线": "routes", "research route": "routes",
    "risk": "risks", "risks": "risks", "风险": "risks",
    "deliverables": "deliverables", "deliverable": "deliverables", "交付物": "deliverables",
    "stop conditions": "stop_conditions", "停止条件": "stop_conditions",
    "rules": "rules", "规则": "rules",
    "validation": "validation", "验证": "validation", "验证协议": "validation",
    "holdout": "holdout", "留出集": "holdout",
}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _split_sections(text: str) -> dict[str, str]:
    matches = list(HEADING_RE.finditer(text))
    sections: dict[str, str] = {}
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        title = m.group(2).strip().lower()
        key = SECTION_ALIASES.get(title)
        if key:
            sections[key] = text[start:end].strip()
    return sections


def _first_yaml_block(text: str) -> dict[str, Any] | None:
    for block in FENCE_RE.findall(text):
        try:
            data = yaml.safe_load(block)
        except yaml.YAMLError:
            continue
        if isinstance(data, dict):
            return data
    return None


def _parse_front_matter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    try:
        data = yaml.safe_load(parts[1])
    except yaml.YAMLError:
        return {}, text
    if not isinstance(data, dict):
        return {}, text
    return data, parts[2].lstrip("\n")


def _ascii_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")


def _program_definition(meta: dict[str, Any], body: str) -> dict[str, Any]:
    title = ""
    m = re.search(r"^#\s+(.+?)\s*$", body, re.MULTILINE)
    if m:
        title = m.group(1).strip()
    sections = _split_sections(body)
    objectives = []
    obj_text = sections.get("objectives") or ""
    for line in obj_text.splitlines():
        clean = re.sub(r"^[-*\d.\s]+", "", line).strip()
        if clean:
            objectives.append(clean[:500])
    if not objectives and obj_text:
        objectives = [re.sub(r"\s+", " ", obj_text)[:500]]
    question = ""
    if sections.get("question"):
        question = re.sub(r"\s+", " ", sections["question"]).strip()[:800]
    elif objectives:
        question = objectives[0]
    background = re.sub(r"\s+", " ", sections.get("background", "")).strip()[:4000]
    deliverables = []
    for line in (sections.get("deliverables") or "").splitlines():
        clean = re.sub(r"^[-*\d.\s]+", "", line).strip()
        if clean:
            deliverables.append(clean[:300])
    return {
        "name": str(meta.get("name") or meta.get("title") or title or "").strip()[:120],
        "background": background,
        "question": question,
        "objectives": objectives,
        "deliverables": deliverables or ["研究报告", "评估协议", "可复现实验记录"],
    }


def _program_protocol(body: str, research_type: str) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    sections = _split_sections(body)
    protocol = default_protocol(research_type)
    warnings: list[str] = []
    dataset = protocol["research"]["dataset"]
    if sections.get("dataset"):
        block = _first_yaml_block(sections["dataset"])
        if block:
            dataset.update({k: v for k, v in block.items() if k in (set(dataset) | {"split"})})
        else:
            dataset["name"] = re.sub(r"\s+", " ", sections["dataset"]).strip().splitlines()[0][:200]
            dataset["notes"] = "从 program.md 导入；未提供机器可读 manifest。"
            warnings.append("dataset 来自 Markdown 文本，准备阶段必须补充 manifest 与 SHA-256。")
    baseline = protocol["research"]["baseline"]
    if sections.get("baseline"):
        block = _first_yaml_block(sections["baseline"])
        if block:
            baseline.update({k: v for k, v in block.items() if k in (set(baseline) | {"config"})})
        else:
            baseline["name"] = re.sub(r"\s+", " ", sections["baseline"]).strip().splitlines()[0][:200]
            baseline["description"] = sections["baseline"][:1000]
    evaluation = protocol["research"]["evaluation"]
    if sections.get("evaluation"):
        block = _first_yaml_block(sections["evaluation"])
        if block:
            if isinstance(block.get("metrics"), list):
                evaluation["metrics"] = block["metrics"]
            if block.get("mode"):
                evaluation["mode"] = block["mode"]
            if isinstance(block.get("evaluator"), dict):
                evaluation["evaluator"].update(block["evaluator"])
            if block.get("primary_metric"):
                protocol["research"]["optimization"]["primary_metric"] = block["primary_metric"]
            if block.get("minimum_improvement") is not None:
                protocol["research"]["optimization"]["minimum_improvement"] = block["minimum_improvement"]
        else:
            metrics = []
            for line in sections["evaluation"].splitlines():
                m = re.match(r"^[-*]\s*([A-Za-z_][A-Za-z0-9_]*)", line.strip())
                if m:
                    metrics.append({
                        "name": m.group(1), "description": line.strip("-* ")[:300], "unit": "ratio",
                        "range": [0, 1], "direction": "maximize", "role": "primary" if not metrics else "secondary",
                        "weight": 1.0 if not metrics else 0.5, "minimum_improvement": 0.0,
                        "improvement_type": "absolute", "hard_constraint": False,
                        "statistical_method": "paired_bootstrap",
                    })
            if metrics:
                evaluation["metrics"] = metrics
                protocol["research"]["optimization"]["primary_metric"] = metrics[0]["name"]
            else:
                warnings.append("evaluation 章节无法解析为指标；保留研究类型默认指标。")
    constraints = []
    if sections.get("constraints"):
        for line in sections["constraints"].splitlines():
            m = re.match(r"^[-*]\s*([A-Za-z_][A-Za-z0-9_]*)\s*(<=|>=|<|>|==)\s*([0-9.]+)", line.strip())
            if m:
                constraints.append({"name": m.group(1), "metric": m.group(1), "op": m.group(2), "value": float(m.group(3))})
    if constraints:
        evaluation["constraints"] = constraints
    hypotheses = []
    if sections.get("hypotheses"):
        for line in sections["hypotheses"].splitlines():
            clean = re.sub(r"^[-*\d.\s]+", "", line).strip()
            if clean:
                hypotheses.append({"statement": clean[:800], "rationale": "从 program.md 导入", "falsification": "未在导入文件中明确；需在审核时补充"})
    if hypotheses:
        protocol["research"]["hypotheses"] = hypotheses
    routes = []
    if sections.get("routes"):
        for line in sections["routes"].splitlines():
            clean = re.sub(r"^[-*\d.\s]+", "", line).strip()
            if clean:
                routes.append({"name": clean[:160], "description": "", "risk": ""})
    if routes:
        protocol["research"]["routes"] = routes
    risks = []
    if sections.get("risks"):
        for line in sections["risks"].splitlines():
            clean = re.sub(r"^[-*\d.\s]+", "", line).strip()
            if clean:
                risks.append({"risk": clean[:500], "impact": "", "mitigation": ""})
    if risks:
        protocol["research"]["risks"] = risks
    resources = default_resources(research_type)
    if sections.get("stop_conditions"):
        stops = [re.sub(r"^[-*\d.\s]+", "", l).strip() for l in sections["stop_conditions"].splitlines()]
        stops = [s for s in stops if s]
        if stops:
            resources["stop_conditions"] = stops
    rules = sections.get("rules", "")
    if rules:
        protocol["research"]["strategy"]["notes"] = rules[:4000]
    return protocol, resources, warnings


def _research_yaml(data: dict[str, Any], research_type: str) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    protocol = default_protocol(research_type)
    resources = default_resources(research_type)
    warnings: list[str] = []
    definition = protocol["definition"]
    for key in ("name", "background", "question", "objectives", "deliverables", "references", "workspace"):
        if key in data and data[key] not in (None, "", []):
            definition[key] = data[key]
    if isinstance(data.get("definition"), dict):
        definition.update({k: v for k, v in data["definition"].items() if k in definition})
    source_research = data.get("research") if isinstance(data.get("research"), dict) else data
    target = protocol["research"]
    for key in ("hypotheses", "routes", "risks", "assumptions", "uncertainties"):
        if isinstance(source_research.get(key), list):
            target[key] = source_research[key]
    for key in ("dataset", "baseline", "strategy", "optimization", "permissions"):
        if isinstance(source_research.get(key), dict):
            target[key] = {**(target.get(key) or {}), **source_research[key]}
    if isinstance(source_research.get("evaluation"), dict):
        ev = source_research["evaluation"]
        for key in ("mode", "metrics", "validation", "holdout", "constraints", "evaluator"):
            if key in ev:
                if isinstance(ev[key], dict) and isinstance(target["evaluation"].get(key), dict):
                    target["evaluation"][key] = {**target["evaluation"][key], **ev[key]}
                else:
                    target["evaluation"][key] = ev[key]
    if isinstance(data.get("resources"), dict):
        resources.update(data["resources"])
    if isinstance(data.get("evaluation"), dict) and not isinstance(source_research.get("evaluation"), dict):
        target["evaluation"].update(data["evaluation"])
    return protocol, resources, warnings


def _evaluation_yaml(data: dict[str, Any], protocol: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    ev = protocol["research"]["evaluation"]
    source = data.get("evaluation") if isinstance(data.get("evaluation"), dict) else data
    for key in ("mode", "metrics", "validation", "holdout", "constraints"):
        if key in source:
            ev[key] = source[key]
    if isinstance(source.get("evaluator"), dict):
        ev["evaluator"] = {**ev["evaluator"], **source["evaluator"]}
    if source.get("primary_metric"):
        protocol["research"]["optimization"]["primary_metric"] = source["primary_metric"]
    if source.get("direction"):
        protocol["research"]["optimization"]["direction"] = source["direction"]
    if source.get("minimum_improvement") is not None:
        protocol["research"]["optimization"]["minimum_improvement"] = source["minimum_improvement"]
    return protocol, warnings


def _dataset_manifest(data: dict[str, Any], protocol: dict[str, Any]) -> None:
    ds = protocol["research"]["dataset"]
    for key in ("name", "version", "sha256", "license", "path", "source_url"):
        if key in data and data[key] not in (None, ""):
            ds[key if key != "version" else "name"] = data[key]
    if isinstance(data.get("split"), dict):
        ds["split"] = data["split"]
    if data.get("notes"):
        ds["notes"] = str(data["notes"])[:2000]
    if data.get("n"):
        ds["notes"] = (ds.get("notes") or "") + f" n={data['n']}"


def _resource_yaml(data: dict[str, Any], resources: dict[str, Any]) -> None:
    source = data.get("resources") if isinstance(data.get("resources"), dict) else data
    for key in resources:
        if key in source and source[key] is not None:
            resources[key] = source[key]


def _detect_type(files: list[dict[str, str]], meta: dict[str, Any]) -> str:
    if meta.get("research_type") in RESEARCH_TYPES:
        return meta["research_type"]
    for f in files:
        if f["filename"].endswith((".yaml", ".yml")):
            try:
                data = yaml.safe_load(f["content"])
            except yaml.YAMLError:
                continue
            if isinstance(data, dict) and data.get("research_type") in RESEARCH_TYPES:
                return data["research_type"]
    text = " ".join(f["content"][:4000].lower() for f in files)
    if any(k in text for k in ("prompt", "提示词", "agent")):
        return "prompt_agent_optimization"
    if any(k in text for k in ("paper", "论文", "reproduce", "复现")):
        return "paper_reproduction"
    if any(k in text for k in ("gpu", "显存", "model training", "模型训练")):
        return "model_optimization"
    if any(k in text for k in ("explor", "探索")):
        return "exploratory_research"
    return "algorithm_optimization"


def _safe_repo_path(raw: str) -> Path:
    path = Path(raw).resolve()
    allowed_roots = [ROOT.resolve(), get_settings().workspaces_dir.resolve(), get_settings().data_dir.resolve()]
    if not any(path == root or root in path.parents for root in allowed_roots):
        raise ValueError("repo_path 必须位于项目目录或 runs/workspaces 内")
    if not path.exists() or not path.is_dir():
        raise ValueError("repo_path 不存在或不是目录")
    return path


def analyze_import(
    files: list[dict[str, str]],
    *,
    repo_path: str | None = None,
    research_type: str | None = None,
) -> dict[str, Any]:
    if not files:
        raise ValueError("至少需要上传一个文件")
    total = 0
    clean_files: list[dict[str, str]] = []
    warnings: list[str] = []
    for f in files:
        name = str(f.get("filename") or "").strip()
        content = str(f.get("content") or "")
        if not name:
            raise ValueError("文件名不能为空")
        if Path(name).suffix.lower() not in SUPPORTED_SUFFIXES:
            raise ValueError(f"不支持的文件类型: {name}")
        size = len(content.encode("utf-8"))
        total += size
        if size > MAX_FILE_BYTES:
            raise ValueError(f"{name} 超过 1MB")
        clean_files.append({"filename": Path(name).name, "content": content})
    if total > MAX_TOTAL_BYTES:
        raise ValueError("导入内容超过 4MB")
    program = next((f for f in clean_files if f["filename"].lower() == "program.md"), None)
    meta: dict[str, Any] = {}
    body = program["content"] if program else ""
    if program:
        meta, body = _parse_front_matter(program["content"])
    chosen_type = research_type if research_type in RESEARCH_TYPES else _detect_type(clean_files, meta)
    protocol = default_protocol(chosen_type)
    resources = default_resources(chosen_type)
    definition: dict[str, Any] = {}
    if program:
        definition = _program_definition(meta, body)
        p2, resources, w2 = _program_protocol(body, chosen_type)
        protocol = p2
        if definition:
            protocol["definition"] = {**protocol["definition"], **{k: v for k, v in definition.items() if v}}
        warnings.extend(w2)
    conflicts: list[dict[str, Any]] = []
    for f in clean_files:
        suffix = Path(f["filename"]).suffix.lower()
        lower = f["filename"].lower()
        try:
            if suffix in {".yaml", ".yml"}:
                data = yaml.safe_load(f["content"])
                if not isinstance(data, dict):
                    warnings.append(f"{f['filename']} 不是 YAML 对象，已作为源文档保存")
                    continue
                if lower.startswith("research"):
                    p3, r3, w3 = _research_yaml(data, chosen_type)
                    protocol = _merge_imported(protocol, p3, conflicts, f["filename"])
                    resources = {**resources, **r3}
                    warnings.extend(w3)
                elif lower.startswith("evaluation"):
                    protocol, w4 = _evaluation_yaml(data, protocol)
                    warnings.extend(w4)
                elif lower.startswith("resource"):
                    _resource_yaml(data, resources)
                elif "evaluation" in data or "metrics" in data:
                    protocol, _ = _evaluation_yaml(data, protocol)
                else:
                    warnings.append(f"{f['filename']} 未识别为已知配置，已作为源文档保存")
            elif suffix == ".json":
                data = json.loads(f["content"])
                if isinstance(data, dict) and ("sha256" in data or "split" in data or "dataset" in data or lower.startswith("dataset")):
                    _dataset_manifest(data, protocol)
                else:
                    warnings.append(f"{f['filename']} 未识别为数据集 manifest，已作为源文档保存")
        except (yaml.YAMLError, json.JSONDecodeError) as exc:
            warnings.append(f"{f['filename']} 解析失败：{str(exc)[:200]}")
    if definition:
        for key, val in definition.items():
            if val and protocol["definition"].get(key) in ("", [], None):
                protocol["definition"][key] = val
    if meta:
        for key, val in meta.items():
            if key in {"name", "research_type"}:
                continue
            if key in protocol["definition"] and protocol["definition"].get(key) in ("", [], None):
                protocol["definition"][key] = val
    repo_info = None
    if repo_path:
        path = _safe_repo_path(repo_path)
        commit = None
        git_dir = path / ".git"
        if git_dir.exists():
            try:
                import subprocess

                proc = subprocess.run(
                    ["git", "-C", str(path), "rev-parse", "--short", "HEAD"],
                    capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace",
                )
                if proc.returncode == 0:
                    commit = proc.stdout.strip()
            except (OSError, subprocess.SubprocessError):
                commit = None
        repo_info = {
            "path": str(path),
            "commit": commit,
            "files": sum(1 for p in path.rglob("*") if p.is_file() and ".git" not in p.parts) if path.exists() else 0,
            "note": "仅登记仓库位置与 commit；不会自动执行仓库代码。",
        }
        if not protocol["definition"].get("workspace"):
            try:
                protocol["definition"]["workspace"] = str(path.relative_to(ROOT)).replace("\\", "/")
            except ValueError:
                protocol["definition"]["workspace"] = str(path)
    if not protocol["definition"].get("name"):
        protocol["definition"]["name"] = str(meta.get("name") or "导入的研究项目")[:120]
    if not protocol["definition"].get("question"):
        objectives = protocol["definition"].get("objectives") or []
        protocol["definition"]["question"] = (objectives[0] if objectives else "") or "待补充研究问题"
        warnings.append("导入文件没有明确研究问题，已用第一个目标占位，请在审核时修改。")
    if not protocol["definition"].get("objectives"):
        protocol["definition"]["objectives"] = [f"围绕「{protocol['definition']['question']}」建立可验证研究"]
        warnings.append("导入文件没有研究目标，已生成占位目标。")
    if not protocol["research"].get("hypotheses"):
        protocol["research"]["hypotheses"] = [{
            "statement": f"围绕「{protocol['definition']['question']}」的候选方法能在冻结协议下产生可测量改进。",
            "rationale": "导入文件未提供假设；这是需要用户审核的占位假设。",
            "falsification": "在冻结协议下不能产生超过阈值且统计支持的改进。",
        }]
        warnings.append("导入文件没有研究假设，已生成占位假设（需审核）。")
    if not protocol["research"].get("routes"):
        protocol["research"]["routes"] = [{
            "name": "待细化研究路线", "description": "导入文件未提供路线；准备阶段必须补充。", "risk": "路线不明确",
        }]
        warnings.append("导入文件没有研究路线，已生成占位路线（需审核）。")
    protocol = normalize_protocol(protocol, chosen_type)
    resources = normalize_resources(resources, chosen_type)
    documents = {}
    for f in clean_files:
        documents[f"source/{f['filename']}"] = {
            "title": f["filename"], "content": f["content"], "source": "import",
        }
    return {
        "research_type": chosen_type,
        "definition": protocol["definition"],
        "protocol": protocol,
        "resources": resources,
        "documents": documents,
        "conflicts": conflicts,
        "warnings": warnings,
        "missing": _missing_fields(protocol, chosen_type),
        "repo": repo_info,
        "sha256": _sha(json.dumps({"files": clean_files, "repo": repo_info}, sort_keys=True, ensure_ascii=False)),
        "summary": {
            "files": len(clean_files),
            "research_type": chosen_type,
            "metrics": len(protocol["research"]["evaluation"].get("metrics") or []),
            "hypotheses": len(protocol["research"].get("hypotheses") or []),
            "has_dataset": bool(protocol["research"]["dataset"].get("name")),
        },
    }


def _merge_imported(base: dict[str, Any], incoming: dict[str, Any], conflicts: list[dict[str, Any]], source: str) -> dict[str, Any]:
    """Merge research.yaml over program.md and record value conflicts."""
    out = json.loads(json.dumps(base))
    for key in ("hypotheses", "routes", "risks", "assumptions", "uncertainties"):
        if incoming["research"].get(key):
            out["research"][key] = incoming["research"][key]
    for key in ("dataset", "baseline", "strategy", "optimization", "permissions"):
        inc = incoming["research"].get(key)
        if isinstance(inc, dict) and inc:
            cur = out["research"].get(key) or {}
            for k, v in inc.items():
                if v in (None, "", [], {}):
                    continue
                if k in cur and cur[k] not in (None, "", [], {}) and cur[k] != v:
                    conflicts.append({
                        "path": f"research.{key}.{k}",
                        "sources": ["program.md", source],
                        "values": [cur[k], v],
                        "resolution": "research.yaml 覆盖 program.md",
                    })
                cur[k] = v
            out["research"][key] = cur
    inc_eval = incoming["research"].get("evaluation")
    if isinstance(inc_eval, dict):
        for k, v in inc_eval.items():
            if v in (None, "", [], {}):
                continue
            cur = out["research"]["evaluation"].get(k)
            if cur not in (None, "", [], {}) and cur != v and isinstance(cur, (str, int, float)) and isinstance(v, (str, int, float)):
                conflicts.append({
                    "path": f"research.evaluation.{k}",
                    "sources": ["program.md", source],
                    "values": [cur, v],
                    "resolution": "research.yaml 覆盖 program.md",
                })
            out["research"]["evaluation"][k] = v
    for key in ("background", "question", "objectives", "deliverables", "references", "workspace"):
        v = incoming["definition"].get(key)
        if v not in (None, "", []):
            cur = out["definition"].get(key)
            if cur not in (None, "", []) and cur != v:
                conflicts.append({
                    "path": f"definition.{key}", "sources": ["program.md", source],
                    "values": [cur, v], "resolution": "research.yaml 覆盖 program.md",
                })
            out["definition"][key] = v
    return out


def _missing_fields(protocol: dict[str, Any], research_type: str) -> list[str]:
    missing = []
    definition = protocol["definition"]
    for key, label in (("question", "研究问题"), ("objectives", "研究目标")):
        if not definition.get(key):
            missing.append(label)
    research = protocol["research"]
    if not research["dataset"].get("name"):
        missing.append("数据集名称")
    if not research["baseline"].get("name") and RESEARCH_TYPES[research_type]["requires_baseline"]:
        missing.append("Baseline")
    if not research["evaluation"].get("metrics"):
        missing.append("评估指标")
    if not research.get("hypotheses"):
        missing.append("研究假设")
    return missing


def parse_single_markdown(text: str, research_type: str = "algorithm_optimization") -> dict[str, Any]:
    """Exposed for tests and the import preview UI."""
    return analyze_import([{"filename": "program.md", "content": text}], research_type=research_type)