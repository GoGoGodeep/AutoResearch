"""Preflight checks: the gate between a reviewed protocol and a formal run.

Every check is executed for real.  A capability that is not verified fails
closed; warnings never silently become passes.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import db, resources
from ..config import ROOT, get_settings, new_id, now_iso
from ..events import emit
from ..harness.verification import apply_verification
from . import documents
from .evaluators import evaluator_self_test, verify_metric_declarations
from .schema import DOC_TYPES, normalize_protocol, normalize_resources, protocol_hash, validate_protocol
from .planner import verified_transports
from .rule_router_bridge import run_rule_router_eval
from .types import type_profile

MAX_PROTOCOL_AGE_HOURS = 72


def _check(cid: str, label: str, status: str, detail: str, evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": cid,
        "label": label,
        "status": status,
        "detail": detail,
        "evidence": evidence or {},
    }


def _now() -> str:
    return now_iso()


def _age_hours(iso: str | None) -> float:
    if not iso:
        return 1e9
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 3600)
    except ValueError:
        return 1e9


def _allowed_roots() -> list[Path]:
    settings = get_settings()
    return [ROOT.resolve(), settings.data_dir.resolve(), settings.workspaces_dir.resolve()]


def _safe_dataset_path(raw: str) -> Path:
    path = Path(raw).resolve()
    if not any(path == root or root in path.parents for root in _allowed_roots()):
        raise ValueError("数据集路径必须位于项目目录或 runs/ 内")
    return path


def _sha_path(path: Path) -> str:
    h = hashlib.sha256()
    if path.is_file():
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    if path.is_dir():
        for child in sorted(p for p in path.rglob("*") if p.is_file()):
            rel = child.relative_to(path).as_posix().encode("utf-8")
            h.update(rel)
            with child.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    h.update(chunk)
        return h.hexdigest()
    raise ValueError("数据集路径既不是文件也不是目录")


def _run_command(command: str, workspace: Path, timeout: int = 60) -> dict[str, Any]:
    argv = shlex.split(command, posix=False)
    if not argv:
        return {"ok": False, "reason": "命令为空"}
    env = {
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "PATH": os.environ.get("PATH", ""),
        "PYTHONIOENCODING": "utf-8",
        "AR_SELFTEST": "1",
    }
    try:
        proc = subprocess.run(
            argv, cwd=str(workspace), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "reason": f"{type(exc).__name__}: {exc}"}
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "stdout": (proc.stdout or "")[-2000:],
        "stderr": (proc.stderr or "")[-2000:],
    }


def _dataset_check(project: dict[str, Any], protocol: dict[str, Any], workspace: Path) -> dict[str, Any]:
    research = protocol["research"]
    dataset = research["dataset"]
    kind = dataset.get("kind")
    evaluator = research["evaluation"].get("evaluator") or {}
    if evaluator.get("kind") == "builtin.rule_router" or kind in {"builtin"}:
        from ..evaluation.rule_router import dataset_fingerprint

        actual = dataset_fingerprint()
        declared = str(dataset.get("sha256") or "")
        if declared and declared != actual:
            return _check("dataset.integrity", "数据集完整性", "fail",
                          "内置数据集指纹与协议不一致", {"declared": declared, "actual": actual})
        return _check("dataset.integrity", "数据集完整性", "pass",
                      "内置确定性数据集已生成并计算 SHA-256。",
                      {"kind": "builtin", "sha256": actual, "name": dataset.get("name")})
    if kind == "synthetic":
        generator = str(dataset.get("generator") or "").strip()
        if not generator:
            return _check("dataset.integrity", "数据集完整性", "fail",
                          "合成数据集未定义 generator；准备阶段不能凭空生成数据。",
                          {"kind": kind, "name": dataset.get("name")})
        result = _run_command(generator, workspace, timeout=60)
        return _check("dataset.integrity", "数据集完整性", "pass" if result["ok"] else "fail",
                      "合成数据生成器自检完成。" if result["ok"] else "合成数据生成器执行失败。",
                      {"kind": kind, "result": result})
    raw = str(dataset.get("path") or "").strip()
    if not raw:
        return _check("dataset.integrity", "数据集完整性", "fail", "数据集路径为空")
    try:
        raw_path = Path(raw)
        if raw_path.is_absolute():
            candidates = [raw_path]
        else:
            candidates = [workspace / raw_path, ROOT / raw_path, raw_path]
        path = next((item for item in candidates if item.exists()), candidates[0]).resolve()
        path = _safe_dataset_path(str(path))
    except ValueError as exc:
        return _check("dataset.integrity", "数据集完整性", "fail", str(exc))
    if not path.exists():
        return _check("dataset.integrity", "数据集完整性", "fail", "数据集路径不存在", {"path": str(path)})
    actual = _sha_path(path)
    declared = str(dataset.get("sha256") or "")
    if declared and declared != actual:
        return _check("dataset.integrity", "数据集完整性", "fail",
                      "数据集 SHA-256 不匹配", {"declared": declared, "actual": actual, "path": str(path)})
    status = "pass" if declared else "warn"
    detail = "数据集完整性与协议一致。" if declared else "数据集存在且已计算指纹，但协议未预先声明 SHA-256。"
    if kind == "public" and not dataset.get("license"):
        status = "warn"
        detail += " 公开数据集未记录许可。"
    return _check("dataset.integrity", "数据集完整性", status, detail,
                  {"path": str(path), "sha256": actual, "kind": kind, "license": dataset.get("license")})


def _baseline_check(protocol: dict[str, Any], workspace: Path) -> dict[str, Any]:
    baseline = protocol["research"]["baseline"]
    profile = type_profile(protocol.get("research_type") or "algorithm_optimization")
    kind = baseline.get("kind")
    if not profile["requires_baseline"] and kind in {"none", ""}:
        return _check("baseline.executable", "Baseline 可执行性", "skip", "该研究类型允许暂不定义 Baseline。")
    if kind == "builtin" and baseline.get("ref", "rule_router_v0") == "rule_router_v0":
        config = baseline.get("config") if isinstance(baseline.get("config"), dict) and baseline.get("config") else None
        result = run_rule_router_eval(
            workspace / "baseline_selftest", split="dev", bootstrap_rounds=20,
            timeout=90, config=config,
        )
        if not result.get("ok"):
            return _check("baseline.executable", "Baseline 可执行性", "fail",
                          "内置 Baseline 运行失败。", {"stderr": (result.get("stderr") or "")[-800:]})
        metrics = (result.get("result") or {}).get("candidate") or {}
        return _check("baseline.executable", "Baseline 可执行性", "pass",
                      "内置 Baseline 已在 dev 上真实运行。",
                      {"score": metrics.get("macro_f1"), "accuracy": metrics.get("accuracy"),
                       "latency_ms": metrics.get("avg_latency_ms"), "duration_s": result.get("duration_s")})
    if kind in {"command", "script"}:
        command = str(baseline.get("self_test_command") or "").strip()
        if not command:
            return _check("baseline.executable", "Baseline 可执行性", "fail",
                          "缺少 baseline.self_test_command；预检不会执行未定义契约的命令。")
        if not baseline.get("allow_command_execution"):
            return _check("baseline.executable", "Baseline 可执行性", "fail",
                          "未授权运行自定义 Baseline 命令。")
        result = _run_command(command, workspace, timeout=60)
        return _check("baseline.executable", "Baseline 可执行性", "pass" if result["ok"] else "fail",
                      "自定义 Baseline 自检完成。" if result["ok"] else "自定义 Baseline 自检失败。",
                      result)
    if kind == "repo":
        raw = str(baseline.get("path") or "").strip()
        if not raw:
            return _check("baseline.executable", "Baseline 可执行性", "fail", "仓库 Baseline 缺少 path。")
        try:
            path = _safe_dataset_path(raw)
        except ValueError as exc:
            return _check("baseline.executable", "Baseline 可执行性", "fail", str(exc))
        return _check("baseline.executable", "Baseline 可执行性", "pass" if path.exists() else "fail",
                      "仓库路径已登记；未自动执行仓库代码。", {"path": str(path)})
    return _check("baseline.executable", "Baseline 可执行性", "fail", f"不支持的 Baseline 类型: {kind}")


def _evaluator_check(protocol: dict[str, Any], workspace: Path, *, cwd: Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    evaluation = protocol["research"]["evaluation"]
    evaluator = evaluation.get("evaluator") or {}
    specs = evaluation.get("metrics") or []
    started = _now()
    result = evaluator_self_test(
        evaluator, workspace=workspace / "evaluator_selftest",
        metrics_specs=specs, timeout=90, cwd=cwd or workspace,
    )
    status = "pass" if result.get("ok") else "fail"
    detail = result.get("message") or result.get("reason") or "Evaluator 自检完成。"
    if result.get("missing_metrics"):
        detail += f" 缺少声明指标: {result['missing_metrics']}"
    check = _check("evaluator.executable", "Evaluator 可执行性", status, detail,
                   {"kind": evaluator.get("kind"), "result": result, "started_at": started})
    range_check = _check("evaluator.metric_range", "指标值域", "skip", "未产生可校验的指标输出。")
    metrics = result.get("metrics") or {}
    if metrics:
        out_of_range = []
        for spec in specs:
            name = spec.get("name")
            if name not in metrics:
                continue
            try:
                value = float(metrics[name])
                low, high = spec.get("range") or [0, 1]
                if not (float(low) <= value <= float(high)):
                    out_of_range.append({"metric": name, "value": value, "range": [low, high]})
            except (TypeError, ValueError):
                out_of_range.append({"metric": name, "value": metrics.get(name), "range": spec.get("range")})
        range_check = _check(
            "evaluator.metric_range", "指标值域",
            "fail" if out_of_range else "pass",
            "存在超出声明值域的指标。" if out_of_range else "全部已声明指标均在值域内。",
            {"out_of_range": out_of_range, "metrics": metrics},
        )
    return check, range_check


def _harness_check(protocol: dict[str, Any], resources_plan: dict[str, Any]) -> dict[str, Any]:
    profile = type_profile(protocol.get("research_type") or "algorithm_optimization")
    evaluator = protocol["research"]["evaluation"].get("evaluator") or {}
    enabled = [h.get("provider") for h in resources_plan.get("harnesses", []) if h.get("enabled")]
    verified = {p: verified_transports(p) for p in enabled}
    usable = {p: t for p, t in verified.items() if t}
    requires = resources_plan.get("execution_profile") == "harness_intensive" or evaluator.get("kind") in {"llm_judge", "human", "hybrid"}
    if usable:
        return _check("harness.capability", "Harness 能力", "pass",
                      "至少一个 Harness 传输通道已完成真实往返验证。", {"verified": usable})
    if requires:
        return _check(
            "harness.capability", "Harness 能力", "fail",
            "该协议需要已验证的 Harness 或独立评审通道；当前没有任何已验证通道。草稿会保留，但不会启动正式研究。",
            {"enabled": enabled, "verified": verified, "evaluator": evaluator.get("kind")},
        )
    if enabled:
        return _check("harness.capability", "Harness 能力", "warn",
                      "已启用 Harness 但尚未完成真实往返；本研究可使用本机确定性执行。",
                      {"enabled": enabled, "verified": verified})
    return _check("harness.capability", "Harness 能力", "skip",
                  "未启用 Harness；本协议使用本机评估器。", {"profile": profile["execution_profile"]})


def _gpu_check(resources_plan: dict[str, Any]) -> dict[str, Any]:
    budget = int(resources_plan.get("gpu_budget_mib") or 0)
    if budget <= 0:
        return _check("gpu.resource", "GPU 资源", "skip", "CPU-only 协议，未申请 GPU 预算。")
    ok, reason = resources.gpu_admission(estimated_peak_mib=budget)
    sample = resources.gpu_sample()
    return _check(
        "gpu.resource", "GPU 资源", "pass" if ok else "fail",
        ("GPU 显存准入通过。" if ok else f"GPU 显存准入失败：{reason}"),
        {"requested_mib": budget, "reason": reason, "gpu": sample},
    )


def _permission_check(protocol: dict[str, Any]) -> dict[str, Any]:
    research = protocol["research"]
    evaluation = research["evaluation"]
    evaluator = evaluation.get("evaluator") or {}
    permissions = research.get("permissions") or {}
    holdout = evaluation.get("holdout") or {}
    problems = []
    if not evaluator.get("protected", True):
        problems.append("Evaluator 未受保护")
    if holdout.get("enabled") and not holdout.get("once", True):
        problems.append("Holdout 不是一次评估")
    if holdout.get("enabled") and holdout.get("custodian") != "trusted_finalizer":
        problems.append("Holdout 保管人不是 trusted_finalizer")
    if permissions.get("agent_may_edit_evaluator"):
        problems.append("Agent 可修改 Evaluator")
    if permissions.get("agent_may_read_holdout"):
        problems.append("Agent 可读取 Holdout")
    if not permissions.get("preparation_context_isolated", True):
        problems.append("准备阶段未隔离上下文")
    if evaluator.get("kind") in {"command.custom"} and evaluator.get("command") and not evaluator.get("allow_command_execution"):
        problems.append("自定义评估命令未授权")
    return _check(
        "permissions.isolation", "权限与隔离", "fail" if problems else "pass",
        "；".join(problems) if problems else "评估器保护、Holdout 一次性与上下文隔离均已确认。",
        {"problems": problems},
    )


def _budget_check(resources_plan: dict[str, Any]) -> dict[str, Any]:
    warnings = []
    if resources_plan.get("paid_cost_budget_usd", 0) > 0:
        warnings.append("包含付费成本预算；需要显式审批后才可发生真实费用")
    if resources_plan.get("token_budget") is None and int(resources_plan.get("task_budget") or 0) > 0:
        warnings.append("Token 预算未设置；只能依赖观测到的用量，不能保证上限")
    if resources_plan.get("execution_profile") == "gpu_intensive" and int(resources_plan.get("gpu_budget_mib") or 0) <= 0:
        warnings.append("GPU 密集型研究没有 GPU 预算")
    detail = "预算结构合理。" if not warnings else "；".join(warnings)
    return _check("budget.sanity", "预算合理性", "warn" if warnings else "pass", detail,
                  {"experiment_budget": resources_plan.get("experiment_budget"),
                   "task_budget": resources_plan.get("task_budget"),
                   "wall_time_hours": resources_plan.get("wall_time_hours")})


def _holdout_check(protocol: dict[str, Any]) -> dict[str, Any]:
    holdout = protocol["research"]["evaluation"].get("holdout") or {}
    evaluator = protocol["research"]["evaluation"].get("evaluator") or {}
    if not holdout.get("enabled"):
        return _check("holdout.protocol", "Holdout 协议", "warn", "Holdout 已关闭；泛化结论将受限。")
    if evaluator.get("kind") == "builtin.rule_router":
        return _check("holdout.protocol", "Holdout 协议", "pass",
                      "内置 runner 的 holdout 由受信任 finalizer 一次性读取。",
                      {"split": holdout.get("split"), "custodian": holdout.get("custodian")})
    return _check("holdout.protocol", "Holdout 协议", "warn",
                  "协议声明了 Holdout，但当前本机 runner 只为内置规则路由实现一次性 holdout；其他评估器需要独立 finalizer。",
                  {"evaluator": evaluator.get("kind")})


def run_preflight(
    project: dict[str, Any],
    *,
    require_frozen: bool = True,
    actor: str | None = None,
    write_document: bool = True,
) -> dict[str, Any]:
    research_type = project.get("research_type") or "algorithm_optimization"
    protocol = normalize_protocol(db.json_load(project.get("protocol_json"), {}), research_type)
    resources_plan = normalize_resources(db.json_load(project.get("resources_json"), {}), research_type)
    settings = get_settings()
    workspace = settings.workspaces_dir / project["id"] / "preflight"
    workspace.mkdir(parents=True, exist_ok=True)
    project_repo = settings.workspaces_dir / project["id"] / "repo"
    command_cwd = project_repo if project_repo.exists() else workspace
    validation = validate_protocol(protocol, resources_plan, research_type)
    h = protocol_hash(protocol, resources_plan)
    checks: list[dict[str, Any]] = []
    checks.append(_check(
        "protocol.schema", "协议结构校验",
        "pass" if validation["valid"] else "fail",
        "协议结构完整。" if validation["valid"] else f"{len(validation['errors'])} 个结构错误",
        {"errors": validation["errors"][:20], "warnings": validation["warnings"][:20]},
    ))
    frozen = bool(project.get("protocol_frozen_at")) and project.get("protocol_hash") == h
    checks.append(_check(
        "protocol.frozen", "协议冻结",
        "pass" if frozen else ("warn" if not require_frozen else "fail"),
        "协议已冻结且哈希一致。" if frozen else (
            "协议尚未冻结；本次预检仅用于设计评审。" if not require_frozen else "协议未冻结或哈希已变化。"
        ),
        {"frozen_at": project.get("protocol_frozen_at"), "stored_hash": project.get("protocol_hash"), "hash": h},
    ))
    writable = os.access(workspace, os.W_OK)
    checks.append(_check("workspace.writable", "工作区可写", "pass" if writable else "fail",
                         "预检工作区可写。" if writable else "预检工作区不可写。", {"path": str(workspace)}))
    try:
        checks.append(_dataset_check(project, protocol, command_cwd))
    except Exception as exc:  # a check failure must not hide the others
        checks.append(_check("dataset.integrity", "数据集完整性", "fail", f"检查异常: {type(exc).__name__}: {exc}"))
    try:
        checks.append(_baseline_check(protocol, command_cwd))
    except Exception as exc:
        checks.append(_check("baseline.executable", "Baseline 可执行性", "fail", f"检查异常: {type(exc).__name__}: {exc}"))
    try:
        ev_check, range_check = _evaluator_check(protocol, workspace, cwd=command_cwd)
        checks.extend([ev_check, range_check])
    except Exception as exc:
        checks.append(_check("evaluator.executable", "Evaluator 可执行性", "fail", f"检查异常: {type(exc).__name__}: {exc}"))
    checks.append(_harness_check(protocol, resources_plan))
    checks.append(_gpu_check(resources_plan))
    checks.append(_permission_check(protocol))
    checks.append(_budget_check(resources_plan))
    checks.append(_holdout_check(protocol))
    risks = [
        *[{"kind": "declared", **r} for r in (protocol["research"].get("risks") or []) if isinstance(r, dict)],
        *[{"kind": "warning", "risk": w["message"], "impact": w["path"], "mitigation": "在冻结前处理或在报告中披露"}
          for w in validation["warnings"]],
        *[{"kind": "uncertainty", "risk": u, "impact": "未验证", "mitigation": "通过预检/证据补足"}
          for u in (protocol["research"].get("uncertainties") or [])],
    ]
    failures = [c for c in checks if c["status"] == "fail"]
    warnings = [c for c in checks if c["status"] == "warn"]
    report = {
        "schema": "preflight_report.v1",
        "project_id": project["id"],
        "generated_at": now_iso(),
        "protocol_hash": h,
        "protocol_frozen": frozen,
        "require_frozen": require_frozen,
        "passed": not failures,
        "checks": checks,
        "summary": {"pass": len([c for c in checks if c["status"] == "pass"]),
                    "warn": len(warnings), "fail": len(failures), "skip": len([c for c in checks if c["status"] == "skip"])},
        "blocking": [{"id": c["id"], "detail": c["detail"]} for c in failures],
        "risks": risks,
        "resource_estimate": {
            "experiment_budget": resources_plan.get("experiment_budget"),
            "task_budget": resources_plan.get("task_budget"),
            "gpu_budget_mib": resources_plan.get("gpu_budget_mib"),
            "wall_time_hours": resources_plan.get("wall_time_hours"),
            "preparation_budget": resources_plan.get("preparation_budget"),
        },
    }
    run_id = new_id("pfr")
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO preflight_runs(id,project_id,passed,protocol_hash,checks_json,report_json,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (run_id, project["id"], 1 if report["passed"] else 0, h,
             db.json_dump(checks), db.json_dump(report), report["generated_at"]),
        )
        conn.execute(
            "UPDATE projects SET preflight_json=?, updated_at=? WHERE id=?",
            (db.json_dump(report), now_iso(), project["id"]),
        )
    emit("PREFLIGHT_COMPLETED", project_id=project["id"],
         severity="info" if report["passed"] else "warning",
         payload={"passed": report["passed"], "fail": report["summary"]["fail"],
                  "warn": report["summary"]["warn"], "protocol_hash": h})
    if write_document:
        try:
            refreshed = db.query_one("SELECT * FROM projects WHERE id=?", (project["id"],))
            documents.write_generated_documents(
                refreshed, doc_types=["preflight_report.json"], source="preflight", created_by=actor,
                preflight=report,
            )
        except Exception:
            pass
    return report


def preflight_gate(project: dict[str, Any], *, max_age_hours: int = MAX_PROTOCOL_AGE_HOURS) -> tuple[bool, str]:
    if not project.get("protocol_frozen_at"):
        return False, "研究协议尚未冻结"
    report = db.json_load(project.get("preflight_json"), {})
    if not report:
        return False, "尚未运行 Preflight Check"
    if not report.get("passed"):
        blocking = report.get("blocking") or []
        detail = "；".join(f"{x.get('id')}: {x.get('detail')}" for x in blocking[:4])
        return False, "Preflight Check 未通过" + (f"：{detail}" if detail else "")
    if report.get("protocol_hash") != project.get("protocol_hash"):
        return False, "协议已变更，预检报告过期；请重新运行预检"
    if _age_hours(report.get("generated_at")) > max_age_hours:
        return False, f"预检报告已超过 {max_age_hours} 小时；请重新运行"
    return True, "ok"


def latest_report(pid: str) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM preflight_runs WHERE project_id=? ORDER BY created_at DESC LIMIT 1", (pid,))
    if not row:
        return None
    row["checks"] = db.json_load(row.pop("checks_json"), [])
    row["report"] = db.json_load(row.pop("report_json"), {})
    return row