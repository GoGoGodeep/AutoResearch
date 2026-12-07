"""Generic command-project adapters.

Contract (all paths are absolute and passed through the environment):

* candidate / baseline: reads ``AR_PUBLIC`` and ``AR_CONFIG``, writes
  ``AR_PREDICTIONS`` (``{"predictions": [{"id": ..., "prediction": ...}]}``);
* evaluator: reads ``AR_LABELS`` and ``AR_PREDICTIONS``, writes ``AR_OUT``
  (``{"metrics": {...}, "score": ...}``).

The candidate never receives labels or the full dataset.  Candidate code is
trusted project code; the platform only supplies data/config, matching the
data-only candidate policy.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
from itertools import product
from pathlib import Path
from typing import Any

from ...config import ROOT, get_settings
from ..evaluators import verify_metric_declarations
from .base import CandidateProposal, EvaluationResult


def _base_env(workspace: Path) -> dict[str, str]:
    return {
        "PYTHONPATH": str(ROOT / "src"),
        "PYTHONIOENCODING": "utf-8",
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "PATH": os.environ.get("PATH", ""),
        "TEMP": os.environ.get("TEMP", str(workspace)),
        "TMP": os.environ.get("TMP", str(workspace)),
        "USERPROFILE": os.environ.get("USERPROFILE", ""),
        "AR_WORKSPACE": str(workspace),
    }


def _run(argv: list[str], *, cwd: Path, env: dict[str, str], timeout: int) -> tuple[subprocess.CompletedProcess, float]:
    started = time.perf_counter()
    proc = subprocess.run(
        argv, cwd=str(cwd), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )
    return proc, round(time.perf_counter() - started, 3)


class CommandEvaluator:
    def __init__(self, project_id: str, protocol: dict[str, Any], resources: dict[str, Any]):
        self.project_id = project_id
        self.protocol = protocol
        self.resources = resources
        self.settings = get_settings()
        self.workspace = self.settings.workspaces_dir / project_id / "repo"
        self.workspace.mkdir(parents=True, exist_ok=True)
        research = protocol.get("research") or {}
        self.dataset = research.get("dataset") or {}
        self.baseline = research.get("baseline") or {}
        self.strategy = research.get("strategy") or {}
        self.evaluation = research.get("evaluation") or {}
        self.evaluator = self.evaluation.get("evaluator") or {}
        self.metrics_specs = self.evaluation.get("metrics") or []
        self.optimization = research.get("optimization") or {}
        self.primary_metric = str(self.optimization.get("primary_metric") or "")
        self.timeout = int(self.resources.get("per_experiment_timeout_s") or 120)
        self.dataset_path = self._dataset_path()

    def _dataset_path(self) -> Path:
        raw = str(self.dataset.get("path") or "").strip()
        if raw:
            path = Path(raw)
            if not path.is_absolute():
                path = self.workspace / path
            return path
        return self.workspace / "data" / "dataset.json"

    def ensure_dataset(self) -> None:
        if self.dataset_path.exists():
            return
        generator = str(self.dataset.get("generator") or "").strip()
        if not generator:
            raise FileNotFoundError(f"dataset not found: {self.dataset_path}")
        argv = shlex.split(generator, posix=False)
        env = _base_env(self.workspace)
        env["AR_DATASET"] = str(self.dataset_path)
        proc, _ = _run(argv, cwd=self.workspace, env=env, timeout=self.timeout)
        if proc.returncode != 0 or not self.dataset_path.exists():
            raise RuntimeError(
                f"dataset generator failed: {(proc.stderr or proc.stdout or 'no output')[-1000:]}"
            )

    def _split(self, split: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        self.ensure_dataset()
        data = json.loads(self.dataset_path.read_text(encoding="utf-8"))
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            raise ValueError("dataset must contain a non-empty items list")
        splits = data.get("splits") if isinstance(data, dict) else None
        split_ids = (splits or {}).get(split) if isinstance(splits, dict) else None
        if not split_ids:
            split_ids = [item.get("id") for item in items if isinstance(item, dict)]
        wanted = {str(x) for x in split_ids}
        selected = [item for item in items if isinstance(item, dict) and str(item.get("id")) in wanted]
        if not selected:
            raise ValueError(f"dataset split is empty: {split}")
        label_field = str(self.dataset.get("label_field") or "label")
        public = [
            {key: value for key, value in item.items() if key != label_field}
            for item in selected
        ]
        labels = [
            {"id": item.get("id"), "label": item.get(label_field)}
            for item in selected
            if label_field in item
        ]
        return public, labels

    def _candidate_command(self, baseline: bool) -> str:
        command = str((self.baseline if baseline else self.strategy).get("command")
                      or (self.baseline if baseline else self.strategy).get("candidate_command")
                      or "")
        if not command:
            key = "baseline.command" if baseline else "research.strategy.candidate_command"
            raise ValueError(f"{key} is required for the generic executor")
        return command

    def evaluate(
        self,
        config: dict[str, Any],
        *,
        split: str,
        label: str,
        baseline: bool = False,
        allow_holdout: bool = False,
    ) -> EvaluationResult:
        if baseline and not self.baseline.get("allow_command_execution"):
            raise PermissionError("baseline command is not authorized")
        if not self.evaluator.get("allow_command_execution"):
            raise PermissionError("evaluator command is not authorized")
        eval_dir = self.workspace.parent / "evals" / label
        eval_dir.mkdir(parents=True, exist_ok=True)
        try:
            public, labels = self._split(split)
        except Exception as exc:
            return EvaluationResult(
                ok=False, score=None, metrics={}, primary_metric=self.primary_metric,
                split=split, n=0, duration_s=0.0, exit_code=None, stdout="",
                stderr=f"{type(exc).__name__}: {exc}", command="", workdir=str(eval_dir),
            )
        public_path = eval_dir / "public.json"
        labels_path = eval_dir / "labels.json"
        config_path = eval_dir / "config.json"
        predictions_path = eval_dir / "predictions.json"
        metrics_path = eval_dir / "metrics.json"
        public_path.write_text(json.dumps({"items": public}, ensure_ascii=False, indent=2), encoding="utf-8")
        labels_path.write_text(json.dumps({"labels": labels}, ensure_ascii=False, indent=2), encoding="utf-8")
        config_path.write_text(json.dumps(config or {}, ensure_ascii=False, indent=2), encoding="utf-8")
        for path in (predictions_path, metrics_path):
            if path.exists():
                path.unlink()
        command = self._candidate_command(baseline)
        argv = shlex.split(command, posix=False)
        env = _base_env(self.workspace)
        env.update({
            "AR_PUBLIC": str(public_path),
            "AR_CONFIG": str(config_path),
            "AR_PREDICTIONS": str(predictions_path),
            "AR_SPLIT": split,
            "AR_MODE": "baseline" if baseline else "candidate",
        })
        try:
            proc, duration = _run(argv, cwd=self.workspace, env=env, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            return EvaluationResult(
                ok=False, score=None, metrics={}, primary_metric=self.primary_metric,
                split=split, n=len(public), duration_s=float(self.timeout), exit_code=None,
                stdout="", stderr=f"timeout after {self.timeout}s", command=" ".join(argv),
                workdir=str(self.workspace),
            )
        if proc.returncode != 0 or not predictions_path.exists():
            return EvaluationResult(
                ok=False, score=None, metrics={}, primary_metric=self.primary_metric,
                split=split, n=len(public), duration_s=duration, exit_code=proc.returncode,
                stdout=proc.stdout[-20000:], stderr=proc.stderr[-20000:],
                command=" ".join(argv), workdir=str(self.workspace),
            )
        evaluator_command = str(self.evaluator.get("command") or "")
        if not evaluator_command and self.evaluator.get("evaluate_py"):
            evaluator_command = f'"{sys.executable}" "{self.evaluator["evaluate_py"]}"'
        evaluator_argv = shlex.split(evaluator_command, posix=False)
        if not evaluator_argv:
            return EvaluationResult(
                ok=False, score=None, metrics={}, primary_metric=self.primary_metric,
                split=split, n=len(public), duration_s=duration, exit_code=None,
                stdout=proc.stdout[-20000:], stderr="empty evaluator command",
                command=" ".join(argv), workdir=str(self.workspace),
            )
        eval_env = _base_env(self.workspace)
        eval_env.update({
            "AR_LABELS": str(labels_path),
            "AR_PREDICTIONS": str(predictions_path),
            "AR_OUT": str(metrics_path),
            "AR_SPLIT": split,
            "AR_SELFTEST": "0",
        })
        try:
            eval_proc, eval_duration = _run(
                evaluator_argv, cwd=self.workspace, env=eval_env, timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            return EvaluationResult(
                ok=False, score=None, metrics={}, primary_metric=self.primary_metric,
                split=split, n=len(public), duration_s=duration + float(self.timeout),
                exit_code=None, stdout=proc.stdout[-20000:], stderr="evaluator timeout",
                command=" ".join(argv), workdir=str(self.workspace),
            )
        if eval_proc.returncode != 0 or not metrics_path.exists():
            return EvaluationResult(
                ok=False, score=None, metrics={}, primary_metric=self.primary_metric,
                split=split, n=len(public), duration_s=duration + eval_duration,
                exit_code=eval_proc.returncode, stdout=proc.stdout[-20000:],
                stderr=(eval_proc.stderr or eval_proc.stdout or "evaluator failed")[-20000:],
                command=" ".join(argv), workdir=str(self.workspace),
            )
        try:
            data = json.loads(metrics_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return EvaluationResult(
                ok=False, score=None, metrics={}, primary_metric=self.primary_metric,
                split=split, n=len(public), duration_s=duration + eval_duration,
                exit_code=eval_proc.returncode, stdout=proc.stdout[-20000:],
                stderr=f"evaluator output is not JSON: {exc}", command=" ".join(argv),
                workdir=str(self.workspace),
            )
        metrics = data.get("metrics", data) if isinstance(data, dict) else {}
        if not isinstance(metrics, dict):
            metrics = {}
        missing = verify_metric_declarations(metrics, self.metrics_specs)
        score = metrics.get(self.primary_metric)
        if missing or score is None:
            return EvaluationResult(
                ok=False, score=None, metrics=metrics, primary_metric=self.primary_metric,
                split=split, n=len(public), duration_s=duration + eval_duration,
                exit_code=eval_proc.returncode, stdout=proc.stdout[-20000:],
                stderr=f"missing metrics: {missing or [self.primary_metric]}",
                command=" ".join(argv), workdir=str(self.workspace),
            )
        return EvaluationResult(
            ok=True, score=float(score), metrics=metrics, primary_metric=self.primary_metric,
            split=split, n=len(public), duration_s=duration + eval_duration,
            exit_code=eval_proc.returncode, stdout=proc.stdout[-20000:],
            stderr=eval_proc.stderr[-20000:], command=" ".join(argv),
            workdir=str(self.workspace),
            payload={
                "metrics": metrics,
                "dataset": {"split": split, "n": len(public), "path": str(self.dataset_path)},
                "evaluator": {"kind": self.evaluator.get("kind"), "command": evaluator_command},
            },
        )


class ConfigGridSource:
    def __init__(self, protocol: dict[str, Any]):
        strategy = (protocol.get("research") or {}).get("strategy") or {}
        parameters = strategy.get("parameters") or []
        self.max_candidates = int(strategy.get("max_candidates") or 20)
        self.combos: list[dict[str, Any]] = []
        if isinstance(parameters, list) and parameters:
            names: list[str] = []
            values: list[list[Any]] = []
            for item in parameters:
                if not isinstance(item, dict) or not item.get("name"):
                    continue
                names.append(str(item["name"]))
                vals = item.get("values") or []
                values.append(list(vals) if isinstance(vals, list) else [vals])
            if names and all(values):
                for combo in product(*values):
                    self.combos.append(dict(zip(names, combo)))
                    if len(self.combos) >= self.max_candidates:
                        break

    def propose(
        self,
        *,
        best_config: dict[str, Any],
        used_configs: set[str],
        round_index: int,
    ) -> CandidateProposal | None:
        for config in self.combos:
            digest = hashlib.sha256(
                json.dumps(config, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()[:32]
            if digest in used_configs:
                continue
            move = ", ".join(f"{key}={value}" for key, value in config.items())
            return CandidateProposal(
                config=config,
                move=move or f"candidate-{round_index}",
                rationale="配置网格中的下一个未尝试组合。",
                metadata={"config_hash": digest},
            )
        return None


class CommandHoldoutFinalizer:
    def __init__(self, evaluator: CommandEvaluator):
        self.evaluator = evaluator

    def finalize(
        self,
        *,
        baseline_config: dict[str, Any],
        best_config: dict[str, Any],
        baseline_score: float,
        direction: str,
        minimum_improvement: float,
    ) -> dict[str, Any]:
        base = self.evaluator.evaluate(
            baseline_config, split="holdout", label="holdout_baseline",
            baseline=True, allow_holdout=True,
        )
        cand = self.evaluator.evaluate(
            best_config, split="holdout", label="holdout_candidate", allow_holdout=True,
        )
        if not base.ok or not cand.ok:
            return {
                "valid": False,
                "verified": False,
                "baseline": base.payload,
                "candidate": cand.payload,
                "baseline_metrics": base.metrics,
                "candidate_metrics": cand.metrics,
                "improvement": 0.0,
                "p_improved": None,
                "reason": (cand.stderr or base.stderr or "holdout evaluation failed")[:1000],
            }
        improvement = (
            float(cand.score or 0) - float(base.score or 0)
            if direction == "maximize"
            else float(base.score or 0) - float(cand.score or 0)
        )
        return {
            "valid": True,
            "verified": improvement >= minimum_improvement,
            "baseline": base.payload,
            "candidate": cand.payload,
            "baseline_metrics": base.metrics,
            "candidate_metrics": cand.metrics,
            "baseline_score": base.score,
            "candidate_score": cand.score,
            "improvement": improvement,
            "p_improved": None,
            "statistical_method": "none (deterministic custom evaluator)",
        }