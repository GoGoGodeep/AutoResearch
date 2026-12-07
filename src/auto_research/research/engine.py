from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import budget, db, resources
from ..artifacts import put_json, put_text
from ..config import ROOT, get_settings, new_id, now_iso
from ..events import emit, emit_on
from ..state import set_project_state
from ..experiments.gitops import commit_candidate, ensure_repo, git_exe


def _rule_router_api():
    """Lazy legacy adapter; the generic engine path does not import rule_router."""
    from ..evaluation.rule_router import BASELINE_CONFIG, config_hash, propose_candidate

    return BASELINE_CONFIG, config_hash, propose_candidate

PROGRAM_MD = """# Program: Deterministic Rule Router

## Objective
Improve macro-F1 on the fixed synthetic support-router dev split while keeping
mean inference latency below 5 ms.

## Rules
- Candidates may change only rule weights, class biases and tie-break settings.
- The evaluator, dataset labels and holdout split are protected. Never read or modify them.
- One variable per experiment; every result is recorded, including negative results.
- Report real measured metrics only. No self-reported scores are accepted.
- Holdout is evaluated once, by the trusted finalizer, after the search stops.
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class Engine:
    def __init__(self, once: bool = False):
        self.settings = get_settings()
        self.once = once
        self.running = True
        self.last_monitor = 0.0
        self.last_bridge_scan = 0.0

    # ---------- lifecycle ----------
    def start(self) -> None:
        db.init_db()
        self._acquire_worker_lock()
        self._recover()
        db.set_meta("worker_pid", str(os.getpid()))
        db.set_meta("worker_started_at", now_iso())
        db.set_meta("worker_heartbeat", now_iso())
        db.set_meta("worker_status", "online")
        emit("SYSTEM_WARNING", severity="info", payload={"message": "研究 Worker 已启动", "pid": os.getpid()})

    def _acquire_worker_lock(self) -> None:
        """One research worker per data directory (OS-level advisory lock)."""
        lock_path = self.settings.data_dir / "worker.lock"
        self._lock_handle = open(lock_path, "a+", encoding="utf-8")
        try:
            self._lock_handle.seek(0, 2)
            if self._lock_handle.tell() == 0:
                self._lock_handle.write("0")
                self._lock_handle.flush()
            if os.name == "nt":
                import msvcrt

                self._lock_handle.seek(0)
                msvcrt.locking(self._lock_handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("another research worker already owns this data directory") from exc
        self._lock_handle.seek(0)
        self._lock_handle.truncate()
        self._lock_handle.write(str(os.getpid()))
        self._lock_handle.flush()

    def stop(self) -> None:
        self.running = False
        db.set_meta("worker_status", "stopped")
        db.set_meta("worker_heartbeat", now_iso())
        try:
            if getattr(self, "_lock_handle", None):
                if os.name == "nt":
                    import msvcrt

                    self._lock_handle.seek(0)
                    try:
                        msvcrt.locking(self._lock_handle.fileno(), msvcrt.LK_UNLCK, 1)
                    except OSError:
                        pass
                self._lock_handle.close()
                self._lock_handle = None
        except Exception:
            pass

    def _recover(self) -> None:
        conn = db.get_conn()
        rows = conn.execute("SELECT * FROM experiment_runs WHERE state='running'").fetchall()
        for r in rows:
            conn.execute(
                "UPDATE experiment_runs SET state='interrupted', finished_at=?, error_class='worker_restart' WHERE id=?",
                (now_iso(), r["id"]),
            )
            emit(
                "SYSTEM_WARNING",
                project_id=r["project_id"],
                severity="warning",
                payload={"message": "工作进程重启，运行已中断", "run_id": r["id"]},
            )
        mid = conn.execute(
            "SELECT id,state FROM projects WHERE state IN ('EXECUTING','EVALUATING','VERIFYING','DECIDING','RECORDING','IMPLEMENTING')"
        ).fetchall()
        for p in mid:
            conn.execute("UPDATE projects SET state='RUNNING', phase='reconciled_after_restart', updated_at=? WHERE id=?", (now_iso(), p["id"]))
            emit(
                "SYSTEM_WARNING",
                project_id=p["id"],
                severity="warning",
                payload={"message": "工作进程重启后已完成状态对账", "previous_state": p["state"]},
            )
        conn.execute(
            "UPDATE leases SET active=0 WHERE active=1 AND expires_at < ?", (now_iso(),)
        )
        conn.execute(
            "UPDATE agent_tasks SET state='NEEDS_REVIEW', updated_at=? WHERE state IN ('CLAIMED','RUNNING') AND deadline_at IS NOT NULL AND deadline_at < ?",
            (now_iso(), now_iso()),
        )

    # ---------- loop ----------
    def run_forever(self) -> None:
        self.start()
        try:
            while self.running:
                self.tick()
                if self.once:
                    break
                time.sleep(1.0)
        finally:
            self.stop()

    def tick(self) -> None:
        db.set_meta("worker_heartbeat", now_iso())
        now = time.monotonic()
        if now - self.last_monitor >= 10:
            self.last_monitor = now
            try:
                resources.store_sample()
            except Exception:
                pass
        if now - self.last_bridge_scan >= 5:
            self.last_bridge_scan = now
            try:
                from ..bridge.service import scan_all

                scan_all()
            except Exception:
                pass
        projects = db.query(
            "SELECT * FROM projects WHERE state NOT IN ('DRAFT','PAUSED','COMPLETED','STOPPED','FAILED','BLOCKED','WAITING_APPROVAL') "
            "ORDER BY updated_at ASC LIMIT 4"
        )
        for p in projects:
            try:
                self.step_project(p["id"])
            except Exception as exc:  # surface, do not loop silently
                self._fail_project(p["id"], exc)

    # ---------- control ----------
    def _reload(self, pid: str) -> dict[str, Any]:
        p = db.query_one("SELECT * FROM projects WHERE id=?", (pid,))
        if not p:
            raise KeyError(pid)
        return p

    def step_project(self, pid: str) -> None:
        p = self._reload(pid)
        state = p["state"]
        if state in {"DRAFT", "PAUSED", "COMPLETED", "STOPPED", "FAILED", "BLOCKED", "WAITING_APPROVAL"}:
            return
        if p.get("control") == "stop":
            self._apply_stop(p)
            return
        if p.get("control") == "pause" or state == "PAUSING":
            with db.tx() as conn:
                set_project_state(conn, pid, "PAUSED", phase="paused_by_user", reason="pause requested")
                conn.execute("UPDATE projects SET control='' WHERE id=?", (pid,))
            emit("RESEARCH_PAUSED", project_id=pid, payload={})
            return
        if state == "RESUME" or state == "RESUMING":
            with db.tx() as conn:
                set_project_state(conn, pid, "RUNNING", phase="resumed", reason="resume requested")
            emit("RESEARCH_RESUMED", project_id=pid, payload={})
            return
        cfg = db.json_load(p["config_json"], {})
        demo = cfg.get("demo")
        if cfg.get("execution_adapter") == "command":
            from .generic_engine import step_project as generic_step

            if generic_step(self, p):
                return
        if demo == "rule_router":
            if state == "BASELINING":
                self._baseline(p)
            elif state in {"RUNNING", "PLANNING", "WAITING_FOR_AGENT"}:
                self._cycle(p)
            elif state == "FINALIZING":
                self._finalize(p)
            elif state in {"IMPLEMENTING", "EXECUTING", "EVALUATING", "VERIFYING", "DECIDING", "RECORDING"}:
                # orphaned mid-state without a live run
                with db.tx() as conn:
                    set_project_state(conn, pid, "RUNNING", phase="reconciled", reason="no live run")
            else:
                return
        else:
            # Non-demo projects require a verified harness; never fabricate progress.
            with db.tx() as conn:
                set_project_state(conn, pid, "BLOCKED", phase="harness_required",
                                  reason="no verified harness execution path for this project")
            emit(
                "APPROVAL_REQUIRED", project_id=pid, severity="warning",
                payload={"message": "该项目需要已验证的 Harness 路径或人工导入结果后才能继续"},
            )

    def _apply_stop(self, p: dict[str, Any]) -> None:
        pid = p["id"]
        with db.tx() as conn:
            set_project_state(conn, pid, "STOPPED", phase="stopped", reason="stop requested")
            conn.execute("UPDATE projects SET control='', stopped_at=? WHERE id=?", (now_iso(), pid))
            conn.execute(
                "UPDATE agent_tasks SET state='CANCELLED', updated_at=? WHERE project_id=? AND state IN ('QUEUED','CLAIMED','RUNNING','WAITING_FOR_HARNESS')",
                (now_iso(), pid),
            )
            conn.execute("UPDATE leases SET active=0 WHERE active=1 AND task_id IN (SELECT id FROM agent_tasks WHERE project_id=?)", (pid,))
        emit("RESEARCH_STOPPED", project_id=pid, payload={"note": "external tasks may continue; local dispatch stopped"})

    # ---------- workspace / evaluation ----------
    def _workspace(self, project: dict[str, Any]) -> Path:
        ws = self.settings.workspaces_dir / project["id"]
        ws.mkdir(parents=True, exist_ok=True)
        repo = ws / "repo"
        cfg = db.json_load(project.get("config_json"), {})
        if cfg.get("execution_adapter") == "command":
            # Generic projects bring their own repository/scripts; do not seed
            # the rule-router demo files.
            repo.mkdir(parents=True, exist_ok=True)
            return repo
        BASELINE_CONFIG, _, _ = _rule_router_api()
        if not (repo / "configs").exists():
            files = {
                "program.md": PROGRAM_MD,
                "configs/baseline.json": json.dumps(BASELINE_CONFIG, indent=2),
                "dataset_manifest.json": json.dumps(
                    {"name": "synthetic_support_router_v1", "seed": 20261206, "split": "dev/holdout"}, indent=2
                ),
                "README.md": "Immutable experiment snapshots for the deterministic rule-router demo.\n",
            }
            info = ensure_repo(repo, files, "baseline: rule router v1")
            (ws / "baseline_commit.txt").write_text(info.get("commit", ""), encoding="utf-8")
        return repo

    def _eval(
        self,
        project: dict[str, Any],
        config: dict[str, Any],
        *,
        label: str,
        split: str = "dev",
        bootstrap_seed: int = 11,
        bootstrap_rounds: int = 160,
        allow_holdout: bool = False,
    ) -> dict[str, Any]:
        ws = self.settings.workspaces_dir / project["id"] / "evals" / label
        ws.mkdir(parents=True, exist_ok=True)
        cfg_path = ws / "candidate.json"
        out_path = ws / "result.json"
        cfg_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        if out_path.exists():
            out_path.unlink()
        cmd = [
            sys.executable, "-m", "auto_research.experiments.runner",
            "--config", str(cfg_path), "--split", split,
            "--seed", "20261206", "--bootstrap-rounds", str(bootstrap_rounds),
            "--bootstrap-seed", str(bootstrap_seed), "--out", str(out_path),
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
        t0 = time.perf_counter()
        timeout = min(120, self.settings.execution_timeout)
        try:
            proc = subprocess.run(
                cmd, cwd=str(ws), env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout,
            )
            duration = time.perf_counter() - t0
            result = None
            if out_path.exists():
                try:
                    result = json.loads(out_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    result = None
            return {
                "ok": proc.returncode == 0 and isinstance(result, dict),
                "exit_code": proc.returncode,
                "duration_s": round(duration, 3),
                "result": result,
                "stdout": proc.stdout[-20000:],
                "stderr": proc.stderr[-20000:],
                "command": " ".join(cmd),
                "workdir": str(ws),
            }
        except subprocess.TimeoutExpired:
            return {
                "ok": False, "exit_code": None, "duration_s": round(time.perf_counter() - t0, 3),
                "result": None, "stdout": "", "stderr": f"timeout after {timeout}s", "command": " ".join(cmd),
                "workdir": str(ws), "error_class": "timeout",
            }

    # ---------- baseline ----------
    def _baseline(self, p: dict[str, Any]) -> None:
        pid = p["id"]
        repo = self._workspace(p)
        BASELINE_CONFIG, _, _ = _rule_router_api()
        ev = self._eval(p, BASELINE_CONFIG, label="baseline", split="dev", bootstrap_rounds=120)
        if not ev["ok"] or not ev["result"]:
            with db.tx() as conn:
                set_project_state(conn, pid, "BLOCKED", phase="baseline_failed", reason="baseline evaluation failed")
                conn.execute("UPDATE projects SET error=? WHERE id=?", ((ev["stderr"] or "基线测量失败")[:1000], pid))
            emit("EXPERIMENT_FAILED", project_id=pid, severity="error", payload={"stage": "baseline", "stderr": ev["stderr"][:500]})
            return
        res = ev["result"]
        metrics = res["candidate"]
        art = put_json(res, kind="baseline_result", project_id=pid)
        log = put_text(ev["stdout"] + "\n--- stderr ---\n" + ev["stderr"], kind="log", project_id=pid, suffix=".log")
        baseline = {
            "score": metrics["macro_f1"],
            "accuracy": metrics["accuracy"],
            "per_class": metrics["per_class"],
            "confusion": metrics["confusion"],
            "latency_ms": metrics["avg_latency_ms"],
            "dataset": res["dataset"],
            "artifact_id": art["id"],
            "log_artifact_id": log["id"],
            "evaluated_at": now_iso(),
            "evaluator": res.get("evaluator", {}),
        }
        branch = db.query_one("SELECT * FROM branches WHERE id=?", (p["current_branch_id"],))
        commit = ""
        f = Path(repo) / "baseline_commit.txt"
        if f.exists():
            commit = f.read_text(encoding="utf-8").strip()
        with db.tx() as conn:
            conn.execute(
                "UPDATE projects SET baseline_json=?, best_score=?, started_at=COALESCE(started_at,?) WHERE id=?",
                (db.json_dump(baseline), metrics["macro_f1"], now_iso(), pid),
            )
            if branch:
                conn.execute(
                    "UPDATE branches SET baseline_score=?, best_score=?, best_config_json=?, updated_at=? WHERE id=?",
                    (metrics["macro_f1"], metrics["macro_f1"], db.json_dump(BASELINE_CONFIG), now_iso(), branch["id"]),
                )
            set_project_state(conn, pid, "RUNNING", phase="baseline_ready")
            emit_on(conn, "RESEARCH_STARTED", project_id=pid, payload={
                "baseline_macro_f1": metrics["macro_f1"],
                "dataset": res["dataset"],
                "commit": commit,
            })
        emit("FINDING_DISCOVERED", project_id=pid, payload={
            "title": "Baseline measured", "statement": f"Baseline macro-F1 = {metrics['macro_f1']:.4f} on dev.",
        })

    # ---------- experiment cycle ----------
    def _cycle(self, p: dict[str, Any]) -> None:
        pid = p["id"]
        BASELINE_CONFIG, config_hash, propose_candidate = _rule_router_api()
        status = budget.budget_status(p)
        if status["experiments_used"] >= int(status["limits"]["max_experiments"]):
            self._begin_finalize(p, "实验预算已耗尽")
            return
        if status["runtime_hours_used"] >= float(status["limits"]["max_runtime_hours"]):
            self._begin_finalize(p, "运行时间预算已耗尽")
            return
        if self._no_progress(pid) >= self.settings.no_progress_window:
            self._begin_finalize(p, "连续多轮无改进，触发停止条件")
            return
        branch = db.query_one("SELECT * FROM branches WHERE id=?", (p["current_branch_id"],))
        if not branch:
            raise RuntimeError("project has no branch")
        best_config = db.json_load(branch["best_config_json"], BASELINE_CONFIG)
        best_score = branch["best_score"] if branch["best_score"] is not None else 0.0
        plans = db.query("SELECT treatment_json FROM experiment_plans WHERE project_id=?", (pid,))
        used = {config_hash(db.json_load(pl["treatment_json"], {})) for pl in plans}
        used.add(config_hash(best_config))
        rnd = db.query_one("SELECT COUNT(*) AS n FROM experiment_plans WHERE project_id=? AND status!='final_verification'", (pid,))["n"]
        cand = propose_candidate(
            best_config, used, int(rnd), seed=20261206,
            exploration_ratio=self.settings.exploration_ratio,
        )
        if cand.move == "noop":
            self._begin_finalize(p, "没有未尝试的候选")
            return
        now = now_iso()
        hyp_id = new_id("hyp")
        plan_id = new_id("exp")
        run_id = new_id("run")
        baseline = db.json_load(p["baseline_json"], {})
        per_class = baseline.get("per_class", {})
        weakest = min(per_class.items(), key=lambda kv: kv[1]["f1"])[0] if per_class else "UNKNOWN"
        hypothesis = {
            "title": f"规则变异：{cand.move}",
            "question": f"在固定 dev 划分上，{cand.move} 能否提升 macro-F1？",
            "motivation": f"基线混淆显示 {weakest} 类 F1 最低；{cand.rationale}",
            "hypothesis": f"应用 {cand.move} 后，候选配置的 macro-F1 将高于当前最优 {best_score:.4f}。",
            "evidence": [baseline.get("artifact_id"), {"dataset": baseline.get("dataset")}],
            "method": "单变量规则变异；固定评估器；配对 bootstrap。",
            "expected_improvement": 0.01,
            "evaluation_method": "fixed_rule_router_evaluator_v1 / dev / paired bootstrap 160",
            "estimated_cost": {"experiments": 1, "cpu_seconds": 3},
            "risk": "dev 过拟合；关键词重叠导致跨类误判；延迟约束。",
            "falsification_criteria": "macro-F1 提升 < 0.01，或 bootstrap p_improved < 0.9。",
            "novelty": "incremental",
            "parent_refs": [p["best_experiment_id"]] if p["best_experiment_id"] else [],
        }
        plan = {
            "name": f"实验 {rnd + 1}：{cand.move}",
            "control": best_config,
            "treatment": cand.config,
            "variables": {"independent": cand.move, "controlled": ["dataset", "split", "evaluator", "seed"]},
            "metrics": {"primary": "macro_f1", "secondary": ["accuracy", "latency_ms"], "direction": "maximize"},
            "success_threshold": self._min_improvement(p),
        }
        with db.tx() as conn:
            conn.execute(
                """INSERT INTO hypotheses(id,project_id,branch_id,title,question,motivation,hypothesis,evidence_json,method,
                   expected_improvement,evaluation_method,estimated_cost_json,risk,falsification_criteria,novelty,parent_refs_json,
                   status,priority,origin,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    hyp_id, pid, branch["id"], hypothesis["title"], hypothesis["question"], hypothesis["motivation"],
                    hypothesis["hypothesis"], db.json_dump(hypothesis["evidence"]), hypothesis["method"],
                    hypothesis["expected_improvement"], hypothesis["evaluation_method"],
                    db.json_dump(hypothesis["estimated_cost"]), hypothesis["risk"], hypothesis["falsification_criteria"],
                    hypothesis["novelty"], db.json_dump(hypothesis["parent_refs"]), "testing", 0.5,
                    "programmatic_strategy", now, now,
                ),
            )
            conn.execute(
                """INSERT INTO experiment_plans(id,project_id,hypothesis_id,branch_id,name,control_json,treatment_json,
                   variables_json,metrics_json,success_threshold,seeds_json,budget_json,stop_conditions,reproduce_cmd,
                   allowed_paths_json,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    plan_id, pid, hyp_id, branch["id"], plan["name"], db.json_dump(best_config), db.json_dump(cand.config),
                    db.json_dump(plan["variables"]), db.json_dump(plan["metrics"]), plan["success_threshold"],
                    db.json_dump(self.settings.verification_seeds),
                    db.json_dump({"experiments": 1, "timeout_seconds": 120}),
                    "budget exhausted; timeout; evaluator invalid", "autoresearch reproduce --run " + run_id,
                    db.json_dump(["projects/example_cpu", "src/auto_research/evaluation"]), "planned", now,
                ),
            )
            budget.reserve(conn, p, "experiment", experiment_id=plan_id)
            conn.execute(
                """INSERT INTO experiment_runs(id,project_id,experiment_id,attempt,state,config_json,seed,command,
                   workspace,started_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (run_id, pid, plan_id, 1, "running", db.json_dump(cand.config), 20261206, "", "", now, now),
            )
            set_project_state(conn, pid, "PLANNING", phase="hypothesis_generated")
            set_project_state(conn, pid, "IMPLEMENTING", phase="candidate_selected")
            set_project_state(conn, pid, "EXECUTING", phase="running_experiment")
            emit_on(conn, "HYPOTHESIS_GENERATED", project_id=pid, payload={"hypothesis_id": hyp_id, "title": hypothesis["title"]})
            emit_on(conn, "EXPERIMENT_PLANNED", project_id=pid, payload={"experiment_id": plan_id, "move": cand.move})
            emit_on(conn, "EXPERIMENT_STARTED", project_id=pid, payload={"experiment_id": plan_id, "run_id": run_id,
                                                                          "control_score": best_score})

        repo = self._workspace(p)
        snap = commit_candidate(
            repo, plan_id,
            {
                f"configs/{plan_id}.json": json.dumps(cand.config, indent=2),
                f"experiments/{plan_id}.json": json.dumps(
                    {"plan": plan, "hypothesis": hypothesis, "run_id": run_id}, indent=2
                ),
            },
            f"experiment {plan_id}: {cand.move}",
        )
        db.get_conn().execute("UPDATE experiment_runs SET commit_ref=? WHERE id=?", (snap.get("commit", ""), run_id))

        ev = self._eval(p, cand.config, label=plan_id, split="dev", bootstrap_seed=11)
        verification: list[dict[str, Any]] = []
        if ev["ok"]:
            for seed in self.settings.verification_seeds[1:]:
                vr = self._eval(p, cand.config, label=f"{plan_id}_v{seed}", split="dev",
                                bootstrap_seed=seed, bootstrap_rounds=160)
                verification.append(
                    {"seed": seed, "ok": vr["ok"],
                     "p_improved": (vr["result"] or {}).get("bootstrap", {}).get("p_improved"),
                     "improvement": (vr["result"] or {}).get("improvement")}
                )
        self._record_experiment(p, branch, hyp_id, plan_id, run_id, cand, ev, verification, snap, plan, best_score)

    def _record_experiment(
        self, p: dict[str, Any], branch: dict[str, Any], hyp_id: str, plan_id: str, run_id: str,
        cand: Any, ev: dict[str, Any], verification: list[dict[str, Any]], snap: dict[str, Any],
        plan: dict[str, Any], best_score: float,
    ) -> None:
        pid = p["id"]
        now = now_iso()
        result = ev.get("result") or {}
        cand_metrics = result.get("candidate") or {}
        base_metrics = result.get("baseline") or {}
        boot = result.get("bootstrap") or {}
        improvement = float(result.get("improvement") or 0.0)
        constraints = (db.json_load(p["config_json"], {}).get("evaluation", {}) or {}).get("constraints", {})
        max_lat = float(constraints.get("max_latency_ms", 5.0))
        evaluation_valid = bool(
            ev["ok"] and cand_metrics and base_metrics and cand_metrics.get("n") == 1200
            and float(cand_metrics.get("avg_latency_ms") or 0) <= max_lat
        )
        constraints_ok = bool(cand_metrics.get("avg_latency_ms", 999) <= max_lat)
        p_values = [boot.get("p_improved")]
        p_values += [v.get("p_improved") for v in verification if v.get("ok")]
        p_values = [float(x) for x in p_values if x is not None]
        min_p = min(p_values) if p_values else 0.0
        min_imp = self._min_improvement(p)
        better = float(cand_metrics.get("macro_f1") or 0) > best_score
        if not evaluation_valid:
            decision = "retry"
            reason = "评估无效：" + (ev.get("stderr") or "runner failed")[:300]
        elif improvement >= min_imp and min_p >= 0.9 and better and constraints_ok:
            decision = "accept_provisional"
            reason = (
                f"dev macro-F1 {base_metrics.get('macro_f1')} -> {cand_metrics.get('macro_f1')} "
                f"(+{improvement:.4f}), 最小 bootstrap p_improved={min_p:.2f}；尚未做 holdout 最终验证。"
            )
        elif improvement > 0 and better:
            decision = "investigate"
            reason = f"有正向信号 (+{improvement:.4f})，但未达到显著性/门槛 (p_min={min_p:.2f}, 门槛={min_imp})。"
        else:
            decision = "reject"
            reason = f"未超过当前最优 {best_score:.4f} 或相对基线改进不足 (Δ={improvement:.4f}, p_min={min_p:.2f})。"

        eval_art = put_json(result, kind="evaluation", project_id=pid, experiment_id=plan_id) if result else None
        log_text = (ev.get("stdout") or "") + "\n--- stderr ---\n" + (ev.get("stderr") or "")
        log_art = put_text(log_text, kind="log", project_id=pid, experiment_id=plan_id, suffix=".log")
        config_art = put_json(cand.config, kind="candidate_config", project_id=pid, experiment_id=plan_id)
        evidences = [x["id"] for x in (eval_art, log_art, config_art) if x]

        accepts = decision in {"accept_provisional", "accept"}
        result_payload = {
            "dev": cand_metrics,
            "baseline": base_metrics,
            "bootstrap": boot,
            "verification": verification,
            "dataset": result.get("dataset"),
            "evaluator": result.get("evaluator"),
}
        with db.tx() as conn:
            conn.execute(
                "UPDATE budget_reservations SET state='settled', settled_at=? WHERE experiment_id=? AND state='reserved'",
                (now, plan_id),
            )
            conn.execute(
                """UPDATE experiment_runs SET state=?, finished_at=?, exit_code=?, duration_s=?, metrics_json=?,
                   checks_json=?, stdout_ref=?, stderr_ref=?, error_class=? WHERE id=?""",
                (
                    "completed" if evaluation_valid else "failed", now, ev.get("exit_code"),
                    ev.get("duration_s"), db.json_dump(result_payload),
                    db.json_dump({"constraints_satisfied": constraints_ok, "evaluation_valid": evaluation_valid,
                                  "latency_ms": cand_metrics.get("avg_latency_ms"), "max_latency_ms": max_lat}),
                    log_art["id"], log_art["id"], None if evaluation_valid else "evaluation_invalid", run_id,
                ),
            )
            conn.execute("UPDATE experiment_plans SET status=? WHERE id=?", ("completed" if evaluation_valid else "failed", plan_id))
            res_id = new_id("res")
            conn.execute(
                """INSERT INTO experiment_results(id,project_id,run_id,experiment_id,baseline_score,candidate_score,improvement,
                   evaluation_valid,constraints_satisfied,statistical_confidence,metrics_json,checks_json,limitations_json,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    res_id, pid, run_id, plan_id, base_metrics.get("macro_f1"), cand_metrics.get("macro_f1"),
                    improvement, 1 if evaluation_valid else 0, 1 if constraints_ok else 0,
                    min_p, db.json_dump(result_payload),
                    db.json_dump({"verification_min_p": min_p, "seeds": p_values}),
                    db.json_dump(["dev split only; holdout pending final freeze"] if evaluation_valid else ["evaluation invalid"]),
                    now,
                ),
            )
            dec_id = new_id("dec")
            conn.execute(
                "INSERT INTO decisions(id,project_id,experiment_id,result_id,decision,reason,evidence_refs_json,decided_by,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (dec_id, pid, plan_id, res_id, decision, reason, db.json_dump(evidences), "decision_engine", now),
            )
            conn.execute("UPDATE hypotheses SET status=?, updated_at=? WHERE id=?",
                         ("supported" if accepts else "refuted", now, hyp_id))
            if accepts:
                conn.execute(
                    "UPDATE branches SET best_score=?, best_config_json=?, updated_at=? WHERE id=?",
                    (cand_metrics["macro_f1"], db.json_dump(cand.config), now, branch["id"]),
                )
                conn.execute(
                    "UPDATE projects SET best_experiment_id=?, best_score=?, updated_at=? WHERE id=?",
                    (plan_id, cand_metrics["macro_f1"], now, pid),
                )
                finding_id = new_id("fnd")
                conn.execute(
                    "INSERT INTO findings(id,project_id,branch_id,experiment_id,title,statement,kind,confidence,evidence_refs_json,status,created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        finding_id, pid, branch["id"], plan_id,
                        f"{cand.move} 提高 dev macro-F1 至 {cand_metrics['macro_f1']:.4f}",
                        reason, "empirical", min_p, db.json_dump(evidences), "provisional", now,
                    ),
                )
                conn.execute(
                    "INSERT INTO research_memory(id,project_id,kind,title,content,refs_json,confidence,status,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (new_id("mem"), pid, "semantic", f"Accepted mutation {cand.move}",
                     reason + " 适用条件：当前数据集、评估器与延迟约束。", db.json_dump(evidences), min_p, "provisional", now, now),
                )
                emit_on(conn, "FINDING_DISCOVERED", project_id=pid, payload={"finding_id": finding_id, "statement": reason})
            else:
                conn.execute(
                    "INSERT INTO research_memory(id,project_id,kind,title,content,refs_json,confidence,status,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (new_id("mem"), pid, "failure", f"Rejected mutation {cand.move}",
                     reason, db.json_dump(evidences), min_p, "verified", now, now),
                )
            # phase trail for observability
            cur = conn.execute("SELECT state FROM projects WHERE id=?", (pid,)).fetchone()["state"]
            if cur == "EXECUTING":
                set_project_state(conn, pid, "EVALUATING", phase="evaluation_complete")
                set_project_state(conn, pid, "VERIFYING", phase="bootstrap_verified")
                set_project_state(conn, pid, "DECIDING", phase="decision_recorded")
                set_project_state(conn, pid, "RECORDING", phase="memory_updated")
                set_project_state(conn, pid, "RUNNING", phase="experiment_cycle")
            emit_on(conn, "EXPERIMENT_COMPLETED", project_id=pid, payload={
                "experiment_id": plan_id, "decision": decision, "improvement": improvement,
                "baseline": base_metrics.get("macro_f1"), "candidate": cand_metrics.get("macro_f1"),
                "min_p": min_p,
            })
            emit_on(conn, "EXPERIMENT_ACCEPTED" if accepts else "EXPERIMENT_REJECTED", project_id=pid, payload={
                "experiment_id": plan_id, "reason": reason,
            })
            if decision == "retry":
                emit_on(conn, "SYSTEM_WARNING", project_id=pid, severity="warning",
                        payload={"message": "评估需要重试", "experiment_id": plan_id})

    def _min_improvement(self, p: dict[str, Any]) -> float:
        return float((db.json_load(p["config_json"], {}).get("evaluation", {}) or {}).get("minimum_improvement", 0.01))

    def _no_progress(self, pid: str) -> int:
        rows = db.query(
            "SELECT decision FROM decisions WHERE project_id=? ORDER BY created_at DESC LIMIT 12", (pid,)
        )
        n = 0
        for r in rows:
            if r["decision"] in {"accept", "accept_provisional"}:
                break
            n += 1
        return n

    def _begin_finalize(self, p: dict[str, Any], reason: str) -> None:
        with db.tx() as conn:
            set_project_state(conn, p["id"], "FINALIZING", phase="finalizing", reason=reason)
        emit("SYSTEM_WARNING", project_id=p["id"], severity="info", payload={"message": f"finalizing: {reason}"})

    # ---------- finalization ----------
    def _finalize(self, p: dict[str, Any]) -> None:
        pid = p["id"]
        BASELINE_CONFIG, _, _ = _rule_router_api()
        branch = db.query_one("SELECT * FROM branches WHERE id=?", (p["current_branch_id"],))
        best_config = db.json_load(branch["best_config_json"], BASELINE_CONFIG) if branch else BASELINE_CONFIG
        best_plan = db.query_one(
            "SELECT * FROM experiment_plans WHERE project_id=? AND id=?", (pid, p["best_experiment_id"] or "")
        )
        now = now_iso()
        plan_id = new_id("exp")
        run_id = new_id("run")
        with db.tx() as conn:
            conn.execute(
                """INSERT INTO experiment_plans(id,project_id,hypothesis_id,branch_id,name,control_json,treatment_json,
                   variables_json,metrics_json,success_threshold,seeds_json,budget_json,stop_conditions,reproduce_cmd,
                   allowed_paths_json,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    plan_id, pid, None, branch["id"] if branch else "", "Holdout 最终验证",
                    db.json_dump(BASELINE_CONFIG), db.json_dump(best_config),
                    db.json_dump({"independent": "frozen best configuration"}),
                    db.json_dump({"primary": "macro_f1", "split": "holdout"}),
                    self._min_improvement(p), db.json_dump([11]),
                    db.json_dump({"experiments": 0, "holdout_evaluations": 1}),
                    "single holdout evaluation; no retuning", "autoresearch reproduce --run " + run_id,
                    db.json_dump(["src/auto_research/evaluation"]), "final_verification", now,
                ),
            )
            conn.execute(
                """INSERT INTO experiment_runs(id,project_id,experiment_id,attempt,state,config_json,seed,command,
                   workspace,started_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (run_id, pid, plan_id, 1, "running", db.json_dump(best_config), 20261206, "", "", now, now),
            )
        ev = self._eval(p, best_config, label=f"holdout_{plan_id}", split="holdout",
                        bootstrap_seed=11, bootstrap_rounds=200, allow_holdout=True)
        result = ev.get("result") or {}
        cand = result.get("candidate") or {}
        base = result.get("baseline") or {}
        improvement = float(result.get("improvement") or 0.0)
        min_imp = self._min_improvement(p)
        boot = result.get("bootstrap") or {}
        valid = bool(ev["ok"] and cand and base)
        verified = bool(valid and improvement >= min_imp and float(boot.get("p_improved") or 0) >= 0.9)
        art = put_json(result, kind="holdout_result", project_id=pid) if result else None
        log = put_text((ev.get("stdout") or "") + "\n--- stderr ---\n" + (ev.get("stderr") or ""),
                       kind="log", project_id=pid, experiment_id=plan_id, suffix=".log")
        final = {
            "holdout": {
                "candidate": cand, "baseline": base, "improvement": improvement,
                "bootstrap": boot, "valid": valid, "verified": verified,
                "artifact_id": art["id"] if art else None,
            },
            "best_experiment_id": p["best_experiment_id"],
            "best_dev_score": p["best_score"],
            "finalized_at": now,
            "reason": "holdout evaluated once after search freeze",
        }
        with db.tx() as conn:
            conn.execute(
                "UPDATE experiment_runs SET state=?, finished_at=?, exit_code=?, duration_s=?, metrics_json=?, stdout_ref=?, stderr_ref=? WHERE id=?",
                ("completed" if valid else "failed", now_iso(), ev.get("exit_code"), ev.get("duration_s"),
                 db.json_dump({"holdout": cand, "baseline": base, "improvement": improvement, "bootstrap": boot}),
                 log["id"], log["id"], run_id),
            )
            conn.execute("UPDATE experiment_plans SET status='final_verification' WHERE id=?", (plan_id,))
            conn.execute(
                "UPDATE projects SET final_json=?, verified_score=?, updated_at=? WHERE id=?",
                (db.json_dump(final), cand.get("macro_f1"), now_iso(), pid),
            )
            if branch:
                conn.execute("UPDATE branches SET state='frozen', updated_at=? WHERE id=?", (now_iso(), branch["id"]))
            if valid:
                finding_id = new_id("fnd")
                status = "verified" if verified else "provisional"
                statement = (
                    f"Holdout macro-F1 {base.get('macro_f1')} -> {cand.get('macro_f1')} "
                    f"(Δ={improvement:+.4f}, p_improved={boot.get('p_improved')})。"
                )
                conn.execute(
                    "INSERT INTO findings(id,project_id,branch_id,experiment_id,title,statement,kind,confidence,evidence_refs_json,status,created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (finding_id, pid, branch["id"] if branch else None, plan_id,
                     "Holdout 最终验证", statement, "empirical",
                     float(boot.get("p_improved") or 0), db.json_dump([x["id"] for x in (art, log) if x] or []),
                     status, now_iso()),
                )
                conn.execute(
                    "INSERT INTO research_memory(id,project_id,kind,title,content,refs_json,confidence,status,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (new_id("mem"), pid, "semantic", "Final holdout result", statement,
                     db.json_dump([art["id"]] if art else []), float(boot.get("p_improved") or 0), status, now_iso(), now_iso()),
                )
                emit_on(conn, "FINDING_DISCOVERED", project_id=pid, severity="info",
                        payload={"finding_id": finding_id, "verified": verified, "statement": statement})
            set_project_state(conn, pid, "COMPLETED", phase="completed")
        try:
            from ..research.reporting import generate_report

            report = generate_report(pid)
            put_text(report["markdown"], kind="report", project_id=pid, suffix=".md")
            db.get_conn().execute("UPDATE projects SET final_json=? WHERE id=?", (
                db.json_dump({**final, "report": report}), pid,
            ))
        except Exception as exc:
            emit("SYSTEM_WARNING", project_id=pid, severity="warning",
                 payload={"message": "报告生成失败", "error": str(exc)[:300]})
        emit("RESEARCH_STOPPED", project_id=pid, payload={"result": "completed", "verified": verified})

    def _fail_project(self, pid: str, exc: Exception) -> None:
        err = f"{type(exc).__name__}: {exc}"
        try:
            with db.tx() as conn:
                conn.execute("UPDATE projects SET error=?, updated_at=? WHERE id=?", (err[:2000], now_iso(), pid))
                p = conn.execute("SELECT state FROM projects WHERE id=?", (pid,)).fetchone()
                if p and p["state"] not in {"COMPLETED", "STOPPED", "FAILED"}:
                    set_project_state(conn, pid, "BLOCKED", phase="worker_error", reason=err[:500])
            emit("SYSTEM_ERROR", project_id=pid, severity="error",
                 payload={"error": err[:1000], "traceback": traceback.format_exc()[-2000:]})
        except Exception:
            pass






