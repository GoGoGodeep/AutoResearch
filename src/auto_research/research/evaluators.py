"""Dynamic evaluation framework.

Trusted evaluation code only.  Candidate artifacts are data; a custom evaluator
command is executed only when the protocol explicitly grants
``allow_command_execution`` and the preflight has verified its contract.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from ..config import ROOT, get_settings
from .schema import COMMAND_EVALUATORS, EXTERNAL_EVALUATORS

EVALUATOR_REGISTRY: list[dict[str, Any]] = [
    {
        "kind": "builtin.rule_router",
        "label": "内置规则路由评估器",
        "description": "deterministic synthetic router；macro-F1 / accuracy / latency，受保护的 dev/holdout。",
        "external": False,
        "availability": "verified",
        "metrics": ["macro_f1", "accuracy", "latency_ms"],
    },
    {
        "kind": "builtin.classification",
        "label": "内置分类指标",
        "description": "从 predictions.jsonl + labels.jsonl 计算 accuracy / macro_f1 / micro_f1 / precision / recall。",
        "external": False,
        "availability": "verified",
        "metrics": ["accuracy", "macro_f1", "micro_f1", "precision_macro", "recall_macro"],
    },
    {
        "kind": "builtin.evidence_check",
        "label": "内置证据检查器",
        "description": "探索性研究使用：计算主张-证据可追溯覆盖率，不评价结论真伪。",
        "external": False,
        "availability": "verified",
        "metrics": ["evidence_strength", "verified_claims", "total_claims"],
    },
    {
        "kind": "command.custom",
        "label": "自定义评估命令",
        "description": "在项目工作区运行命令，读取 AR_LABELS / AR_PREDICTIONS，写出 AR_OUT metrics.json。",
        "external": False,
        "availability": "requires_permission",
        "metrics": ["任意（必须在协议中声明）"],
    },
    {
        "kind": "llm_judge",
        "label": "LLM-as-a-Judge",
        "description": "需要已验证的评审 Harness 与独立 judge 协议；当前未验证，预检会阻塞。",
        "external": True,
        "availability": "unverified",
        "metrics": ["任意（由 judge 协议声明）"],
    },
    {
        "kind": "human",
        "label": "人工评估",
        "description": "需要人工评分记录与双人复核；平台不伪造人工评分。",
        "external": True,
        "availability": "unverified",
        "metrics": ["任意（由人工量表声明）"],
    },
    {
        "kind": "hybrid",
        "label": "混合评估",
        "description": "自动套件 + 人工/LLM 抽查；外部通道未验证时预检阻塞。",
        "external": True,
        "availability": "unverified",
        "metrics": ["任意（组合）"],
    },
]


def evaluator_registry() -> list[dict[str, Any]]:
    return [dict(x) for x in EVALUATOR_REGISTRY]


def _ratio(num: float, den: float) -> float:
    return round(num / den, 6) if den else 0.0


def classification_metrics(labels: list[str], predictions: list[str]) -> dict[str, Any]:
    if len(labels) != len(predictions):
        raise ValueError("labels and predictions must have the same length")
    n = len(labels)
    if n == 0:
        raise ValueError("empty evaluation set")
    classes = sorted(set(labels) | set(predictions))
    per_class: dict[str, dict[str, float]] = {}
    f1s = []
    precisions = []
    recalls = []
    tp_total = 0
    fp_total = 0
    fn_total = 0
    for cls in classes:
        tp = sum(1 for t, p in zip(labels, predictions) if t == cls and p == cls)
        fp = sum(1 for t, p in zip(labels, predictions) if t != cls and p == cls)
        fn = sum(1 for t, p in zip(labels, predictions) if t == cls and p != cls)
        tp_total += tp
        fp_total += fp
        fn_total += fn
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        precisions.append(precision)
        recalls.append(recall)
        f1s.append(f1)
        per_class[cls] = {
            "precision": round(precision, 6),
            "recall": round(recall, 6),
            "f1": round(f1, 6),
            "support": tp + fn,
        }
    micro_precision = tp_total / (tp_total + fp_total) if tp_total + fp_total else 0.0
    micro_recall = tp_total / (tp_total + fn_total) if tp_total + fn_total else 0.0
    micro_f1 = (
        2 * micro_precision * micro_recall / (micro_precision + micro_recall)
        if micro_precision + micro_recall else 0.0
    )
    return {
        "accuracy": round(sum(1 for t, p in zip(labels, predictions) if t == p) / n, 6),
        "macro_f1": round(sum(f1s) / len(f1s), 6),
        "micro_f1": round(micro_f1, 6),
        "precision_macro": round(sum(precisions) / len(precisions), 6),
        "recall_macro": round(sum(recalls) / len(recalls), 6),
        "n": n,
        "per_class": per_class,
    }


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("evaluation file too large")
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def evaluate_predictions(
    labels_path: Path,
    predictions_path: Path,
    *,
    latency_ms: float | None = None,
) -> dict[str, Any]:
    labels_rows = read_jsonl(labels_path)
    pred_rows = read_jsonl(predictions_path)
    labels = [str(r.get("label", r.get("target", ""))) for r in labels_rows]
    preds = [str(r.get("prediction", r.get("label", ""))) for r in pred_rows]
    metrics = classification_metrics(labels, preds)
    if latency_ms is not None:
        metrics["latency_ms"] = round(float(latency_ms), 6)
    return metrics


def evidence_metrics(claims: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(claims)
    verified = 0
    for c in claims:
        evidence = c.get("evidence") or []
        if any(isinstance(e, dict) and (e.get("verified") is True or e.get("artifact_id")) for e in evidence):
            verified += 1
    return {
        "evidence_strength": _ratio(verified, total),
        "verified_claims": verified,
        "total_claims": total,
        "n": total,
    }


def normalize_metric(value: float, spec: dict[str, Any]) -> float:
    low, high = spec.get("range") or [0, 1]
    try:
        low, high = float(low), float(high)
    except (TypeError, ValueError):
        low, high = 0.0, 1.0
    if high <= low:
        high = low + 1.0
    x = max(low, min(high, float(value)))
    ratio = (x - low) / (high - low)
    return 1.0 - ratio if spec.get("direction") == "minimize" else ratio


def weighted_score(metrics: dict[str, Any], specs: list[dict[str, Any]]) -> dict[str, Any]:
    weighted = [m for m in specs if float(m.get("weight") or 0) > 0]
    total_weight = sum(float(m.get("weight") or 0) for m in weighted)
    contributions = []
    score = 0.0
    for spec in weighted:
        name = spec.get("name")
        if name not in metrics:
            continue
        w = float(spec.get("weight") or 0) / total_weight if total_weight else 0.0
        norm = normalize_metric(metrics[name], spec)
        score += norm * w
        contributions.append({
            "metric": name, "weight": round(w, 6), "value": metrics[name],
            "normalized": round(norm, 6),
        })
    return {"score": round(score, 6), "contributions": contributions}


def constraint_results(metrics: dict[str, Any], constraints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = []
    for c in constraints or []:
        name = c.get("metric")
        if name not in metrics:
            results.append({"metric": name, "ok": False, "reason": "metric absent"})
            continue
        value = float(metrics[name])
        target = float(c.get("value"))
        op = c.get("op")
        ok = {
            "<=": value <= target, "<": value < target,
            ">=": value >= target, ">": value > target,
            "==": abs(value - target) < 1e-9,
        }.get(op, False)
        results.append({"metric": name, "op": op, "value": value, "target": target, "ok": ok})
    return results


def metric_improvement(spec: dict[str, Any], baseline: float, candidate: float) -> float:
    direction = spec.get("direction", "maximize")
    raw = candidate - baseline
    if direction == "minimize":
        raw = -raw
    if spec.get("improvement_type") == "relative":
        base = abs(baseline) if baseline else 1.0
        return raw / base
    return raw


def pareto_front(records: list[dict[str, Any]], objectives: list[dict[str, Any]]) -> list[int]:
    """Return indices of non-dominated records. Objectives: metric, direction."""
    front: list[int] = []
    for i, a in enumerate(records):
        dominated = False
        for j, b in enumerate(records):
            if i == j:
                continue
            better_or_equal = True
            strictly_better = False
            for obj in objectives:
                name = obj.get("metric")
                direction = obj.get("direction", "maximize")
                av = float(a.get(name) or 0)
                bv = float(b.get(name) or 0)
                if direction == "minimize":
                    av, bv = -av, -bv
                if bv < av:
                    better_or_equal = False
                    break
                if bv > av:
                    strictly_better = True
            if better_or_equal and strictly_better:
                dominated = True
                break
        if not dominated:
            front.append(i)
    return front


def _metric_outputs(metrics: dict[str, Any]) -> dict[str, Any]:
    out = dict(metrics)
    if "latency_ms" not in out and "avg_latency_ms" in out:
        out["latency_ms"] = out["avg_latency_ms"]
    return out


def verify_metric_declarations(metrics: dict[str, Any], specs: list[dict[str, Any]]) -> list[str]:
    missing = []
    values = _metric_outputs(metrics)
    for spec in specs:
        name = spec.get("name")
        if name not in values:
            missing.append(name)
            continue
        try:
            float(values[name])
        except (TypeError, ValueError):
            missing.append(name)
    return missing


def evaluator_self_test(
    evaluator: dict[str, Any],
    *,
    workspace: Path,
    metrics_specs: list[dict[str, Any]],
    timeout: int = 60,
    cwd: Path | None = None,
) -> dict[str, Any]:
    """Run a bounded, real self-test for one evaluator.

    The fixture is intentionally tiny.  A successful self-test proves the
    contract, not research quality.
    """
    kind = str(evaluator.get("kind", ""))
    t0 = time.perf_counter()
    if kind == "builtin.rule_router":
        from .rule_router_bridge import run_rule_router_eval

        result = run_rule_router_eval(
            workspace / "evaluator_selftest",
            split="dev",
            bootstrap_rounds=20,
            timeout=timeout,
        )
        if not result.get("ok"):
            return {
                "ok": False, "kind": kind, "status": "failed",
                "reason": (result.get("stderr") or "runner failed")[-800:],
                "duration_s": round(time.perf_counter() - t0, 3),
            }
        metrics = result["result"]["candidate"]
        missing = verify_metric_declarations(metrics, metrics_specs)
        return {
            "ok": not missing, "kind": kind, "status": "verified" if not missing else "contract_mismatch",
            "metrics": {k: metrics.get(k) for k in ("macro_f1", "accuracy", "avg_latency_ms")},
            "missing_metrics": missing,
            "duration_s": round(time.perf_counter() - t0, 3),
            "message": "内置规则路由评估器已在 dev 上真实运行（20 轮 bootstrap 自检）。",
        }
    if kind == "builtin.classification":
        workspace.mkdir(parents=True, exist_ok=True)
        labels = workspace / "selftest_labels.jsonl"
        preds = workspace / "selftest_predictions.jsonl"
        rows = [("A", "A"), ("A", "B"), ("B", "B"), ("B", "B"), ("C", "C"), ("C", "A")]
        labels.write_text("\n".join(json.dumps({"id": i, "label": t}) for i, (t, _) in enumerate(rows)), encoding="utf-8")
        preds.write_text("\n".join(json.dumps({"id": i, "prediction": p}) for i, (_, p) in enumerate(rows)), encoding="utf-8")
        metrics = evaluate_predictions(labels, preds, latency_ms=0.2)
        missing = verify_metric_declarations(metrics, metrics_specs)
        return {
            "ok": not missing, "kind": kind, "status": "verified" if not missing else "contract_mismatch",
            "metrics": metrics, "missing_metrics": missing,
            "duration_s": round(time.perf_counter() - t0, 3),
            "message": "内置分类指标已在固定小样本上真实计算。",
        }
    if kind == "builtin.evidence_check":
        claims = [
            {"claim": "fixture claim verified", "evidence": [{"artifact_id": "art_fixture", "verified": True}]},
            {"claim": "fixture claim missing", "evidence": []},
        ]
        metrics = evidence_metrics(claims)
        missing = verify_metric_declarations(metrics, metrics_specs)
        return {
            "ok": not missing, "kind": kind, "status": "verified" if not missing else "contract_mismatch",
            "metrics": metrics, "missing_metrics": missing,
            "duration_s": round(time.perf_counter() - t0, 3),
            "message": "证据检查器已在固定主张集上运行；它只检查可追溯性。",
        }
    if kind in COMMAND_EVALUATORS:
        if not evaluator.get("allow_command_execution"):
            return {"ok": False, "kind": kind, "status": "blocked", "reason": "未授权运行自定义评估命令"}
        workspace.mkdir(parents=True, exist_ok=True)
        labels = workspace / "labels.jsonl"
        preds = workspace / "predictions.jsonl"
        rows = [("yes", "yes"), ("yes", "no"), ("no", "no"), ("no", "no")]
        labels.write_text("\n".join(json.dumps({"id": i, "label": t}) for i, (t, _) in enumerate(rows)), encoding="utf-8")
        preds.write_text("\n".join(json.dumps({"id": i, "prediction": p}) for i, (_, p) in enumerate(rows)), encoding="utf-8")
        out = workspace / "metrics.json"
        command = str(evaluator.get("command") or "")
        if not command and evaluator.get("evaluate_py"):
            command = f'"{sys.executable}" "{evaluator["evaluate_py"]}"'
        try:
            argv = shlex.split(command, posix=False)
        except ValueError as exc:
            return {"ok": False, "kind": kind, "status": "failed", "reason": f"命令无法解析: {exc}"}
        if not argv:
            return {"ok": False, "kind": kind, "status": "failed", "reason": "命令为空"}
        env = {
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
            "PATH": os.environ.get("PATH", ""),
            "PYTHONIOENCODING": "utf-8",
            "AR_LABELS": str(labels),
            "AR_PREDICTIONS": str(preds),
            "AR_OUT": str(out),
            "AR_SELFTEST": "1",
        }
        try:
            proc = subprocess.run(
                argv, cwd=str(cwd or workspace), env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "kind": kind, "status": "failed", "reason": f"命令超时（{timeout}s）"}
        except OSError as exc:
            return {"ok": False, "kind": kind, "status": "failed", "reason": f"命令无法启动: {exc}"}
        if proc.returncode != 0:
            return {"ok": False, "kind": kind, "status": "failed",
                    "reason": (proc.stderr or proc.stdout or "command failed")[-800:]}
        if not out.exists():
            return {"ok": False, "kind": kind, "status": "contract_mismatch", "reason": "命令没有写出 AR_OUT metrics.json"}
        try:
            metrics = json.loads(out.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return {"ok": False, "kind": kind, "status": "contract_mismatch", "reason": f"metrics.json 不是合法 JSON: {exc}"}
        if not isinstance(metrics, dict):
            return {"ok": False, "kind": kind, "status": "contract_mismatch", "reason": "metrics.json 必须是对象"}
        if isinstance(metrics.get("metrics"), dict):
            metrics = metrics["metrics"]
        missing = verify_metric_declarations(metrics, metrics_specs)
        return {
            "ok": not missing, "kind": kind, "status": "verified" if not missing else "contract_mismatch",
            "metrics": metrics, "missing_metrics": missing,
            "duration_s": round(time.perf_counter() - t0, 3),
            "message": "自定义评估命令已在 4 条 fixture 上真实执行。",
        }
    if kind in EXTERNAL_EVALUATORS:
        return {
            "ok": False, "kind": kind, "status": "blocked",
            "reason": f"{kind} 评审通道尚未完成能力验证；平台不会伪造评审分数。",
            "duration_s": round(time.perf_counter() - t0, 3),
        }
    return {"ok": False, "kind": kind, "status": "unsupported", "reason": f"未知评估器 {kind}"}


def run_command_evaluator(
    evaluator: dict[str, Any],
    *,
    labels: Path,
    predictions: Path,
    workspace: Path,
    timeout: int = 120,
) -> dict[str, Any]:
    if not evaluator.get("allow_command_execution"):
        raise PermissionError("custom evaluator command not authorized")
    command = str(evaluator.get("command") or "")
    if not command and evaluator.get("evaluate_py"):
        command = f'"{sys.executable}" "{evaluator["evaluate_py"]}"'
    argv = shlex.split(command, posix=False)
    if not argv:
        raise ValueError("empty evaluator command")
    out = workspace / "metrics.json"
    if out.exists():
        out.unlink()
    env = {
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "PATH": os.environ.get("PATH", ""),
        "PYTHONIOENCODING": "utf-8",
        "AR_LABELS": str(labels),
        "AR_PREDICTIONS": str(predictions),
        "AR_OUT": str(out),
    }
    proc = subprocess.run(
        argv, cwd=str(workspace), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )
    if proc.returncode != 0 or not out.exists():
        raise RuntimeError((proc.stderr or proc.stdout or "evaluator failed")[-1500:])
    data = json.loads(out.read_text(encoding="utf-8"))
    return data.get("metrics", data) if isinstance(data, dict) else {}


def evaluate_candidate_with_protocol(
    protocol: dict[str, Any],
    *,
    labels_path: Path | None,
    predictions_path: Path | None,
    workspace: Path,
) -> dict[str, Any]:
    research = protocol.get("research") or {}
    evaluation = research.get("evaluation") or {}
    evaluator = evaluation.get("evaluator") or {}
    specs = evaluation.get("metrics") or []
    kind = evaluator.get("kind")
    if kind == "builtin.classification" or kind == "command.custom":
        if not labels_path or not predictions_path:
            raise ValueError("labels and predictions are required for this evaluator")
        if kind == "builtin.classification":
            metrics = evaluate_predictions(labels_path, predictions_path)
        else:
            metrics = run_command_evaluator(
                evaluator, labels=labels_path, predictions=predictions_path, workspace=workspace
            )
        missing = verify_metric_declarations(metrics, specs)
        if missing:
            raise ValueError(f"evaluator output missing declared metrics: {missing}")
        return {"metrics": metrics, "missing": missing, "mode": evaluation.get("mode", "single")}
    if kind == "builtin.evidence_check":
        claims_path = workspace / "claims.json"
        claims = json.loads(claims_path.read_text(encoding="utf-8")) if claims_path.exists() else []
        metrics = evidence_metrics(claims)
        return {"metrics": metrics, "missing": verify_metric_declarations(metrics, specs), "mode": "single"}
    raise ValueError(f"evaluator {kind} cannot be executed by the local trusted runner")