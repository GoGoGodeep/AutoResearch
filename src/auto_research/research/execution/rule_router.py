"""Rule-router adapter for the generic execution contracts.

The legacy demo still uses the engine's original path.  These classes expose
the same rule-router behaviour through ``CandidateSource`` /
``EvaluatorAdapter`` / ``HoldoutFinalizer`` so the engine no longer has to be
the only place that knows about rule_router.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from ...config import ROOT, get_settings
from ...evaluation.rule_router import BASELINE_CONFIG, config_hash, propose_candidate
from .base import CandidateProposal, EvaluationResult


class RuleRouterSource:
    def __init__(self, *, exploration_ratio: float = 0.3, seed: int = 20261206):
        self.exploration_ratio = exploration_ratio
        self.seed = seed

    def propose(
        self,
        *,
        best_config: dict[str, Any],
        used_configs: set[str],
        round_index: int,
    ) -> CandidateProposal | None:
        candidate = propose_candidate(
            best_config or BASELINE_CONFIG, used_configs, round_index,
            seed=self.seed, exploration_ratio=self.exploration_ratio,
        )
        if candidate.move == "noop":
            return None
        return CandidateProposal(
            config=candidate.config,
            move=candidate.move,
            rationale=candidate.rationale,
            metadata={"config_hash": config_hash(candidate.config)},
        )


class RuleRouterEvaluator:
    def __init__(self, project_id: str):
        self.project_id = project_id
        self.settings = get_settings()

    def evaluate(
        self,
        config: dict[str, Any],
        *,
        split: str,
        label: str,
        baseline: bool = False,
        allow_holdout: bool = False,
    ) -> EvaluationResult:
        ws = self.settings.workspaces_dir / self.project_id / "evals" / label
        ws.mkdir(parents=True, exist_ok=True)
        cfg_path = ws / "candidate.json"
        out_path = ws / "result.json"
        cfg_path.write_text(json.dumps(config or BASELINE_CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")
        if out_path.exists():
            out_path.unlink()
        cmd = [
            sys.executable, "-m", "auto_research.experiments.runner",
            "--config", str(cfg_path), "--split", split,
            "--seed", "20261206", "--bootstrap-rounds", "160",
            "--bootstrap-seed", "11", "--out", str(out_path),
        ]
        env = {
            "PYTHONPATH": str(ROOT / "src"),
            "PYTHONIOENCODING": "utf-8",
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
            "PATH": os.environ.get("PATH", ""),
            "TEMP": os.environ.get("TEMP", str(self.settings.data_dir)),
            "TMP": os.environ.get("TMP", str(self.settings.data_dir)),
            "USERPROFILE": os.environ.get("USERPROFILE", ""),
        }
        if allow_holdout:
            env["AR_ALLOW_HOLDOUT"] = "1"
        started = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd, cwd=str(ws), env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=self.settings.execution_timeout,
            )
            duration = round(time.perf_counter() - started, 3)
            result = None
            if out_path.exists():
                try:
                    result = json.loads(out_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    result = None
            candidate = (result or {}).get("candidate") or {}
            score = candidate.get("macro_f1")
            return EvaluationResult(
                ok=proc.returncode == 0 and isinstance(result, dict) and score is not None,
                score=float(score) if score is not None else None,
                metrics=candidate,
                primary_metric="macro_f1",
                split=split,
                n=int(candidate.get("n") or 0),
                duration_s=duration,
                exit_code=proc.returncode,
                stdout=proc.stdout[-20000:],
                stderr=proc.stderr[-20000:],
                command=" ".join(cmd),
                workdir=str(ws),
                payload=result or {},
            )
        except subprocess.TimeoutExpired:
            return EvaluationResult(
                ok=False, score=None, metrics={}, primary_metric="macro_f1",
                split=split, n=0, duration_s=round(time.perf_counter() - started, 3),
                exit_code=None, stdout="", stderr="timeout", command=" ".join(cmd),
                workdir=str(ws), payload={},
            )


class RuleRouterHoldoutFinalizer:
    def __init__(self, evaluator: RuleRouterEvaluator):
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
        base = self.evaluator.evaluate(baseline_config, split="holdout", label="holdout_baseline",
                                       baseline=True, allow_holdout=True)
        cand = self.evaluator.evaluate(best_config, split="holdout", label="holdout_candidate",
                                       allow_holdout=True)
        improvement = (
            float(cand.score or 0) - float(base.score or 0)
            if direction == "maximize"
            else float(base.score or 0) - float(cand.score or 0)
        )
        p_improved = float(((cand.payload or {}).get("bootstrap") or {}).get("p_improved") or 0.0)
        verified = bool(cand.ok and base.ok and improvement >= minimum_improvement and p_improved >= 0.9)
        return {
            "baseline": base.payload,
            "candidate": cand.payload,
            "baseline_metrics": base.metrics,
            "candidate_metrics": cand.metrics,
            "improvement": improvement,
            "p_improved": p_improved,
            "valid": bool(cand.ok and base.ok),
            "verified": verified,
        }