from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import typer

from . import budget, db, resources
from .config import ROOT, get_settings, new_id, now_iso
from .harness.discovery import discover_all, discover_provider
from .research.engine import Engine
from .research import quickstart as quickstart_service
from .research.reporting import generate_report
from .state import set_project_state

app = typer.Typer(add_completion=False, help="Auto Research Lab control CLI (auxiliary entry point).")
harness_app = typer.Typer(help="Harness discovery and handoff tests.")
token_app = typer.Typer(help="Worker API tokens.")
app.add_typer(harness_app, name="harness")
app.add_typer(token_app, name="token")


def _pyproject_env() -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "PYTHONIOENCODING": "utf-8",
    }


def _pick(project: str | None) -> dict[str, Any]:
    db.init_db()
    if project:
        p = db.query_one("SELECT * FROM projects WHERE id=? OR name=?", (project, project))
    else:
        p = db.query_one("SELECT * FROM projects ORDER BY updated_at DESC LIMIT 1")
    if not p:
        typer.secho("no project found", fg=typer.colors.RED)
        raise typer.Exit(2)
    return p


def _table(rows: list[dict[str, Any]], cols: list[str]) -> None:
    if not rows:
        typer.echo("(empty)")
        return
    widths = {c: max(len(c), *(len(str(r.get(c, ""))) for r in rows)) for c in cols}
    typer.echo("  ".join(c.ljust(widths[c]) for c in cols))
    typer.echo("  ".join("-" * widths[c] for c in cols))
    for r in rows:
        typer.echo("  ".join(str(r.get(c, "")).ljust(widths[c]) for c in cols))


def _print_quickstart(result: dict[str, Any]) -> None:
    state = result.get("project_state")
    color = typer.colors.GREEN if result.get("started") else (
        typer.colors.YELLOW if result.get("waiting_for_agent") else typer.colors.RED
    )
    typer.secho(
        f"project={result.get('project_id')}  job={result.get('job_id')}  "
        f"state={state}  started={result.get('started')}",
        fg=color,
    )
    summary = result.get("summary") or {}
    if summary:
        typer.echo(
            f"  {summary.get('name') or ''}\n"
            f"  metric={summary.get('primary_metric')} {summary.get('direction')} "
            f"min={summary.get('minimum_improvement')}  "
            f"metrics={summary.get('metrics')}  budget={summary.get('experiment_budget')}"
        )
        dataset = summary.get("dataset") or {}
        typer.echo(
            f"  dataset={dataset.get('name')} ({dataset.get('kind')}, {dataset.get('size')}, "
            f"{dataset.get('split')})"
        )
        baseline = summary.get("baseline") or {}
        evaluator = summary.get("evaluator") or {}
        typer.echo(f"  baseline={baseline.get('name')} ({baseline.get('kind')})  "
                   f"evaluator={evaluator.get('kind')}")
    readiness = result.get("readiness") or {}
    if readiness.get("task_id"):
        typer.echo(f"  agent task: {readiness['task_id']}")
    blocking = readiness.get("blocking") or []
    if blocking:
        typer.secho("  blockers:", fg=typer.colors.YELLOW)
        for item in blocking[:10]:
            label = item.get("path") or item.get("id")
            typer.echo(f"    - {label}: {item.get('detail')}")
    if result.get("error"):
        typer.secho(f"  error: {result['error']}", fg=typer.colors.RED)


@app.command()
def init() -> None:
    """Initialize database, directories and harness registry."""
    settings = get_settings()
    settings.ensure_dirs()
    db.init_db(seed_demo=True)
    result = discover_all(store=True)
    typer.secho(f"Initialized at {settings.data_dir}", fg=typer.colors.GREEN)
    for provider, data in result["providers"].items():
        typer.echo(f"  {provider:12} {data['version'] or '?':10} running={data['process_running']} path={data['install_path']}")
    typer.echo("\nStart:  autoresearch serve")
    typer.echo("Docs:   README.md / docs/HARNESS_CAPABILITIES.md")


@app.command()
def serve(
    host: str = typer.Option(None, help="Bind host; default 127.0.0.1"),
    port: int = typer.Option(None, help="Bind port; default 8080"),
    lan: bool = typer.Option(False, "--lan", help="Bind 0.0.0.0 and allow the local subnet (explicit opt-in)."),
    no_worker: bool = typer.Option(False, "--no-worker", help="Do not spawn the research worker."),
    reload: bool = typer.Option(False, "--reload", help="Dev reload (API only)."),
) -> None:
    """Start API + research worker. Unified entry point."""
    settings = get_settings()
    settings.ensure_dirs()
    db.init_db()
    if lan:
        os.environ["AR_LAN"] = "1"
        cidrs = settings.allowed_lan_cidrs
        if not cidrs:
            import psutil

            for addrs in psutil.net_if_addrs().values():
                for a in addrs:
                    if a.family.name == "AF_INET" and not a.address.startswith("127."):
                        cidrs = [str(__import__("ipaddress").ip_network(a.address + "/24", strict=False))]
                        break
                if cidrs:
                    break
        os.environ["AR_ALLOWED_CIDRS"] = ",".join(cidrs)
        settings.lan_enabled = True
        settings.allowed_lan_cidrs = cidrs
        host = host or "0.0.0.0"
        typer.secho(f"LAN mode enabled. Allowed CIDRs: {cidrs or 'NONE'}", fg=typer.colors.YELLOW)
        typer.secho("Authentication is still required. Use HTTPS for long-term LAN exposure.", fg=typer.colors.YELLOW)
    host = host or settings.host
    port = port or settings.port

    import socket

    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            ip = info[4][0]
            if ":" not in ip:
                ips.add(ip)
    except OSError:
        pass
    typer.secho(f"\n  Auto Research Lab  http://127.0.0.1:{port}", fg=typer.colors.CYAN)
    for ip in sorted(ips):
        if not ip.startswith("127."):
            typer.echo(f"  LAN                 http://{ip}:{port}")
    typer.echo("")

    worker_proc = None
    if not no_worker:
        from .api.deps import worker_online

        if worker_online():
            typer.echo("worker: already online")
        else:
            log = open(settings.logs_dir / "worker.out", "a", encoding="utf-8")
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            worker_proc = subprocess.Popen(
                [sys.executable, "-m", "auto_research.worker_main"],
                cwd=str(ROOT), env=_pyproject_env(), stdout=log, stderr=subprocess.STDOUT,
                creationflags=flags,
            )
            time.sleep(1.2)
            if worker_proc.poll() is not None:
                typer.secho("worker: failed to start (another worker may hold the data directory)", fg=typer.colors.RED)
                worker_proc = None
            else:
                typer.echo(f"worker: started pid={worker_proc.pid}")
    import uvicorn

    try:
        if reload:
            uvicorn.run("auto_research.api.app:app", host=host, port=port, reload=True, log_level="info")
        else:
            from .api.app import create_app

            uvicorn.run(create_app(), host=host, port=port, log_level="info", access_log=False)
    finally:
        if worker_proc and worker_proc.poll() is None:
            typer.echo("stopping spawned worker...")
            try:
                worker_proc.terminate()
                worker_proc.wait(timeout=10)
            except Exception:
                worker_proc.kill()


@app.command()
def worker(once: bool = typer.Option(False, "--once")) -> None:
    """Run the durable research worker in the foreground."""
    db.init_db()
    engine = Engine(once=once)
    typer.echo(f"worker starting pid={os.getpid()} once={once}")
    engine.run_forever()


@app.command()
def run(project: str = typer.Option(None, "--project", "-p"), max_cycles: int = typer.Option(0, help="0 = until pause/stop/terminal")) -> None:
    """Start a project and run the engine in the foreground."""
    p = _pick(project)
    if p["state"] not in {"DRAFT", "READY", "BLOCKED"}:
        typer.secho(f"cannot start from {p['state']}", fg=typer.colors.RED)
        raise typer.Exit(2)
    cfg = db.json_load(p["config_json"], {})
    if cfg.get("demo") != "rule_router":
        typer.secho("only the deterministic rule_router demo can auto-run without a verified harness", fg=typer.colors.RED)
        raise typer.Exit(2)
    with db.tx() as conn:
        if p["state"] != "READY":
            set_project_state(conn, p["id"], "READY", phase="validated")
        set_project_state(conn, p["id"], "BASELINING", phase="baseline_pending")
        conn.execute("UPDATE projects SET started_at=COALESCE(started_at,?), control='', error=NULL WHERE id=?",
                     (now_iso(), p["id"]))
    db.emit("RESEARCH_STARTED", project_id=p["id"], payload={"action": "cli_run"})
    engine = Engine(once=False)
    try:
        engine.start()
    except RuntimeError as exc:
        typer.secho(str(exc), fg=typer.colors.RED)
        raise typer.Exit(3)
    cycles = 0
    try:
        while engine.running:
            engine.tick()
            cycles += 1
            p = db.query_one("SELECT state,phase,best_score,error FROM projects WHERE id=?", (p["id"],))
            typer.echo(f"[{cycles}] {p['state']:12} {p['phase']:24} best={p['best_score']}")
            if p["state"] in {"COMPLETED", "STOPPED", "FAILED", "BLOCKED", "PAUSED"}:
                break
            if max_cycles and cycles >= max_cycles:
                break
            time.sleep(0.6)
    except KeyboardInterrupt:
        typer.echo("\ninterrupted; state is durable, resume with `autoresearch worker`")
    finally:
        engine.stop()


@app.command()
def research(
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True, help="研究协议 Markdown 文件"),
    mode: str = typer.Option("deterministic", "--mode", help="deterministic | agent-first"),
    allow_external_transfer: bool = typer.Option(
        False, "--allow-external-transfer",
        help="agent-first 必须显式授权把文档发送给已验证 Harness",
    ),
    provider: str = typer.Option(None, "--provider", help="指定 Harness provider"),
    start: bool = typer.Option(True, "--start/--no-start", help="预检通过后立即启动"),
    wait_seconds: int = typer.Option(0, "--wait-seconds", min=0, max=600, help="等待 Agent 完成的秒数"),
    as_json: bool = typer.Option(False, "--json", help="输出机器可读 JSON"),
) -> None:
    """一次调用完成：Markdown -> 项目 -> 审核/冻结/预检 -> 启动。

    这是编排层；科学字段门禁、预检和证据规则不会被跳过。缺少可执行资源时
    会返回 BLOCKED 及具体阻塞项，不会伪造启动。
    """
    db.init_db()
    normalized = {
        "agent-first": "agent_first",
        "agent_first": "agent_first",
        "deterministic": "deterministic",
    }.get(mode, mode)
    if normalized not in {"deterministic", "agent_first"}:
        typer.secho(f"未知模式：{mode}（可选 deterministic / agent-first）", fg=typer.colors.RED, err=True)
        raise typer.Exit(2)
    try:
        content = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        typer.secho(f"无法读取文件（需要 UTF-8）：{exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    try:
        result = quickstart_service.quickstart(
            [{"filename": path.name, "content": content}],
            mode=normalized,
            allow_external_transfer=allow_external_transfer,
            provider=provider,
            start=start,
            wait_seconds=wait_seconds,
            actor=None,
        )
    except Exception as exc:
        typer.secho(f"quickstart 失败：{type(exc).__name__}: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    if as_json:
        typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_quickstart(result)
    if result.get("waiting_for_agent"):
        typer.secho("Agent 任务已排队；完成后运行 research-resume 继续。", fg=typer.colors.YELLOW)
    if start and not result.get("started") and not result.get("waiting_for_agent"):
        raise typer.Exit(1)


@app.command("research-resume")
def research_resume(
    project: str = typer.Argument(..., help="项目 ID"),
    start: bool = typer.Option(True, "--start/--no-start", help="预检通过后立即启动"),
    wait_seconds: int = typer.Option(0, "--wait-seconds", min=0, max=600, help="等待 Agent 完成的秒数"),
    as_json: bool = typer.Option(False, "--json", help="输出机器可读 JSON"),
) -> None:
    """继续一个 agent-first 或已中断的 quickstart 项目。"""
    db.init_db()
    try:
        result = quickstart_service.drive(project, start=start, wait_seconds=wait_seconds, actor=None)
    except Exception as exc:
        typer.secho(f"resume 失败：{type(exc).__name__}: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    if as_json:
        typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_quickstart(result)
    if start and not result.get("started") and not result.get("waiting_for_agent"):
        raise typer.Exit(1)


@app.command()
def status() -> None:
    """Show project status."""
    db.init_db()
    rows = db.query("SELECT * FROM projects WHERE archived=0 ORDER BY updated_at DESC")
    out = []
    for p in rows:
        b = db.json_load(p["baseline_json"], {})
        f = db.json_load(p["final_json"], {})
        counts = db.query_one(
            "SELECT COUNT(*) AS n FROM experiment_plans WHERE project_id=? AND status!='final_verification'", (p["id"],)
        )["n"]
        out.append({
            "id": p["id"], "state": p["state"], "phase": p["phase"], "experiments": counts,
            "baseline": b.get("score"), "best": p["best_score"], "holdout": (f.get("holdout") or {}).get("candidate", {}).get("macro_f1"),
            "verified": bool((f.get("holdout") or {}).get("verified")), "name": p["name"][:28],
        })
    _table(out, ["id", "state", "phase", "experiments", "baseline", "best", "holdout", "verified", "name"])


@app.command()
def pause(project: str = typer.Option(None, "--project", "-p")) -> None:
    p = _pick(project)
    with db.tx() as conn:
        conn.execute("UPDATE projects SET control='pause', updated_at=? WHERE id=?", (now_iso(), p["id"]))
    db.emit("RESEARCH_PAUSED", project_id=p["id"], payload={"action": "cli_pause"})
    typer.echo("pause requested; takes effect at the next safe checkpoint")


@app.command()
def resume(project: str = typer.Option(None, "--project", "-p")) -> None:
    p = _pick(project)
    if p["state"] not in {"PAUSED", "BLOCKED"}:
        typer.secho(f"cannot resume from {p['state']}", fg=typer.colors.RED)
        raise typer.Exit(2)
    with db.tx() as conn:
        conn.execute("UPDATE projects SET control='', error=NULL WHERE id=?", (p["id"],))
        set_project_state(conn, p["id"], "RESUMING", phase="resume_pending")
    db.emit("RESEARCH_RESUMED", project_id=p["id"], payload={"action": "cli_resume"})
    typer.echo("resume requested")


@app.command()
def stop(project: str = typer.Option(None, "--project", "-p")) -> None:
    p = _pick(project)
    with db.tx() as conn:
        conn.execute("UPDATE projects SET control='stop' WHERE id=?", (p["id"],))
    db.emit("RESEARCH_STOPPED", project_id=p["id"], payload={"action": "cli_stop", "note": "external tasks may continue"})
    typer.echo("stop requested; local dispatch will stop")


@app.command()
def experiments(project: str = typer.Option(None, "--project", "-p"), limit: int = 50) -> None:
    p = _pick(project)
    rows = db.query(
        """SELECT pl.id, pl.name, res.baseline_score, res.candidate_score, res.improvement, d.decision, r.commit_ref
           FROM experiment_plans pl LEFT JOIN experiment_runs r ON r.experiment_id=pl.id
           LEFT JOIN experiment_results res ON res.run_id=r.id LEFT JOIN decisions d ON d.experiment_id=pl.id
           WHERE pl.project_id=? ORDER BY pl.created_at DESC LIMIT ?""",
        (p["id"], limit),
    )
    for r in rows:
        r["commit"] = (r["commit_ref"] or "")[:10]
        r["name"] = r["name"][:44]
    _table(rows, ["id", "name", "baseline_score", "candidate_score", "improvement", "decision", "commit"])


@app.command()
def branches(project: str = typer.Option(None, "--project", "-p")) -> None:
    p = _pick(project)
    rows = db.query("SELECT id,name,state,is_primary,baseline_score,best_score FROM branches WHERE project_id=?", (p["id"],))
    _table(rows, ["id", "name", "state", "is_primary", "baseline_score", "best_score"])


@app.command()
def compare(exp_a: str, exp_b: str) -> None:
    """Compare two experiments."""
    db.init_db()
    rows = []
    for eid in (exp_a, exp_b):
        plan = db.query_one("SELECT * FROM experiment_plans WHERE id=?", (eid,))
        if not plan:
            typer.secho(f"experiment not found: {eid}", fg=typer.colors.RED)
            raise typer.Exit(2)
        res = db.query_one("SELECT * FROM experiment_results WHERE experiment_id=? ORDER BY created_at DESC LIMIT 1", (eid,))
        dec = db.query_one("SELECT * FROM decisions WHERE experiment_id=? ORDER BY created_at DESC LIMIT 1", (eid,))
        rows.append({
            "id": eid, "name": plan["name"][:36],
            "candidate": res["candidate_score"] if res else None,
            "baseline": res["baseline_score"] if res else None,
            "delta": res["improvement"] if res else None,
            "p_min": res["statistical_confidence"] if res else None,
            "decision": dec["decision"] if dec else None,
        })
    _table(rows, ["id", "name", "baseline", "candidate", "delta", "p_min", "decision"])
    a = db.json_load(db.query_one("SELECT treatment_json FROM experiment_plans WHERE id=?", (exp_a,))["treatment_json"], {})
    b = db.json_load(db.query_one("SELECT treatment_json FROM experiment_plans WHERE id=?", (exp_b,))["treatment_json"], {})
    typer.echo("\nconfig A: " + json.dumps(a, ensure_ascii=False)[:800])
    typer.echo("config B: " + json.dumps(b, ensure_ascii=False)[:800])


@app.command("budget")
def budget_status(project: str = typer.Option(None, "--project", "-p")) -> None:
    p = _pick(project)
    typer.echo(json.dumps(budget.budget_status(p), ensure_ascii=False, indent=2))


@app.command()
def report(project: str = typer.Option(None, "--project", "-p"), out: str = typer.Option(None)) -> None:
    p = _pick(project)
    result = generate_report(p["id"])
    settings = get_settings()
    path = Path(out) if out else settings.reports_dir / f"{p['id']}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result["markdown"], encoding="utf-8")
    typer.secho(f"report written: {path}", fg=typer.colors.GREEN)
    if not out:
        typer.echo(result["markdown"][:1500])


@app.command()
def reproduce(
    run_id: str = typer.Option(..., "--run"),
    allow_holdout: bool = typer.Option(False, "--allow-holdout", help="Explicitly reproduce a final holdout run."),
) -> None:
    """Re-execute a recorded experiment using the trusted evaluator."""
    db.init_db()
    run = db.query_one("SELECT * FROM experiment_runs WHERE id=?", (run_id,))
    if not run:
        typer.secho("run not found", fg=typer.colors.RED)
        raise typer.Exit(2)
    project = db.query_one("SELECT * FROM projects WHERE id=?", (run["project_id"],))
    plan = db.query_one("SELECT * FROM experiment_plans WHERE id=?", (run["experiment_id"],))
    config = db.json_load(run["config_json"], {})
    is_holdout = plan and plan["status"] == "final_verification"
    if is_holdout and not allow_holdout:
        typer.secho("this is a holdout run; re-running consumes the holdout. Pass --allow-holdout explicitly.", fg=typer.colors.RED)
        raise typer.Exit(2)
    engine = Engine(once=True)
    ev = engine._eval(project, config, label=f"cli_repro_{run_id}", split="holdout" if is_holdout else "dev",
                      bootstrap_seed=11, allow_holdout=is_holdout)
    cand = (ev.get("result") or {}).get("candidate", {})
    stored = db.query_one("SELECT candidate_score FROM experiment_results WHERE run_id=? ORDER BY created_at DESC LIMIT 1", (run_id,))
    typer.echo(json.dumps({
        "ok": ev.get("ok"), "reproduced_macro_f1": cand.get("macro_f1"),
        "stored_macro_f1": stored["candidate_score"] if stored else None,
        "match": bool(stored and cand.get("macro_f1") == stored["candidate_score"]),
        "duration_s": ev.get("duration_s"), "stderr": (ev.get("stderr") or "")[-600:],
    }, ensure_ascii=False, indent=2))


@app.command()
def validate(project: str = typer.Option(None, "--project", "-p")) -> None:
    db.init_db()
    projects = [db.query_one("SELECT * FROM projects WHERE id=? OR name=?", (project, project))] if project else db.query("SELECT * FROM projects")
    ok = True
    for p in projects:
        if not p:
            typer.secho("project not found", fg=typer.colors.RED)
            raise typer.Exit(2)
        cfg = db.json_load(p["config_json"], {})
        ev = cfg.get("evaluation") or {}
        issues = []
        if cfg.get("demo") == "rule_router" and ev.get("profile") != "fixed_rule_router_evaluator_v1":
            issues.append("evaluator profile is not protected")
        if not ev.get("protect_evaluator", False):
            issues.append("protect_evaluator is false")
        if float(ev.get("minimum_improvement", -1)) < 0:
            issues.append("minimum_improvement invalid")
        typer.echo(f"{p['id']}: {'OK' if not issues else 'INVALID'} {('; '.join(issues))}")
        ok = ok and not issues
    if not ok:
        raise typer.Exit(1)


@app.command()
def doctor(gpu_test: bool = typer.Option(True, "--gpu-test/--no-gpu-test"), strict: bool = False) -> None:
    """Diagnose environment, database, GPU, web build and harnesses."""
    settings = get_settings()
    settings.ensure_dirs()
    db.init_db()
    checks: list[tuple[str, bool, str]] = []
    typer.echo(f"Python      : {sys.version.split()[0]}")
    typer.echo(f"Root        : {settings.root}")
    typer.echo(f"Data dir    : {settings.data_dir}")
    web_ok = (settings.web_dist / "index.html").exists()
    checks.append(("web build", web_ok, str(settings.web_dist)))
    disk = __import__("psutil").disk_usage(str(settings.data_dir.anchor or "C:\\"))
    checks.append(("disk", disk.free > 2 * 1024**3, f"{disk.free / 1024**3:.1f} GB free"))
    gpu = resources.gpu_sample()
    checks.append(("gpu telemetry", bool(gpu.get("available")), str(gpu.get("error") or gpu.get("mem_total_mib"))))
    if gpu_test:
        code = "import json;from auto_research.gpu_smoke import run;print(json.dumps(run()))"
        try:
            proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=90,
                                  encoding="utf-8", errors="replace", env=_pyproject_env())
            data = json.loads(proc.stdout.strip().splitlines()[-1])
            checks.append(("cuda kernel", bool(data.get("ok")), f"{data.get('device')} {data.get('error', '')}"[:160]))
            typer.echo(f"GPU smoke   : {data.get('status')} {data.get('device', '')} {data.get('duration_ms', '')} ms")
        except Exception as exc:
            checks.append(("cuda kernel", False, str(exc)[:160]))
    try:
        from .experiments.gitops import git_exe

        git = git_exe()
        ver = subprocess.run([git, "--version"], capture_output=True, text=True, timeout=10).stdout.strip() if git else ""
        checks.append(("git", bool(git), ver or "not found"))
        typer.echo(f"Git         : {ver or 'not found'}")
    except Exception as exc:
        checks.append(("git", False, str(exc)))
    result = discover_all(store=True)
    for provider, data in result["providers"].items():
        typer.echo(f"Harness     : {provider:12} version={data['version']} running={data['process_running']} install={data['install_path']}")
    worker_pid = db.get_meta("worker_pid")
    alive = False
    try:
        import psutil

        alive = bool(worker_pid and psutil.Process(int(worker_pid)).is_running())
    except Exception:
        pass
    checks.append(("worker", alive, f"pid={worker_pid}"))
    typer.echo(f"Worker      : {'online' if alive else 'offline'} (pid={worker_pid})")
    counts = {
        "projects": db.query_one("SELECT COUNT(*) AS n FROM projects")["n"],
        "experiments": db.query_one("SELECT COUNT(*) AS n FROM experiment_plans")["n"],
        "tasks": db.query_one("SELECT COUNT(*) AS n FROM agent_tasks")["n"],
    }
    typer.echo(f"Database    : {counts}")
    typer.echo("")
    for name, ok, detail in checks:
        typer.secho(f"  {'PASS' if ok else 'WARN'}  {name:16} {detail}", fg=typer.colors.GREEN if ok else typer.colors.YELLOW)
    failed = [c for c in checks if not c[1]]
    if strict and failed:
        raise typer.Exit(1)


@harness_app.command("discover")
def harness_discover() -> None:
    db.init_db()
    result = discover_all(store=True)
    rows = []
    for provider, d in result["providers"].items():
        rows.append({
            "provider": provider, "version": d["version"], "running": d["process_running"],
            "install": (d["install_path"] or "")[:48], "cli": bool(d["cli"]),
        })
    _table(rows, ["provider", "version", "running", "cli", "install"])
    typer.echo("\nCapabilities are recorded as verified/unverified/unsupported/blocked in docs/HARNESS_CAPABILITIES.md.")


@harness_app.command("registry")
def harness_registry() -> None:
    from .harness.discovery import registry_document

    db.init_db()
    typer.echo(json.dumps(registry_document(), ensure_ascii=False, indent=2))


@harness_app.command("test")
def harness_test(
    provider: str = typer.Option(..., "--provider"),
    mode: str = typer.Option("manual", "--mode"),
) -> None:
    from .bridge.service import create_task

    db.init_db()
    project = db.query_one("SELECT * FROM projects ORDER BY created_at LIMIT 1")
    if not project:
        typer.secho("create a project first", fg=typer.colors.RED)
        raise typer.Exit(2)
    nonce = new_id("nonce")
    task = create_task(
        project["id"], role="worker_selftest", provider=provider, mode=mode,
        objective=f"Return structured_result.nonce='{nonce}' and structured_result.echo='ok'. One task only; no external tools; no loop.",
        test_nonce=nonce,
    )
    typer.secho(f"test task created: {task['task_id']} nonce={nonce}", fg=typer.colors.GREEN)
    typer.echo(f"handoff: {task['handoff']}")
    typer.echo("\nVerification is PENDING until a real result is imported with the matching nonce.")


@token_app.command("create")
def token_create(name: str = typer.Option(..., "--name"), provider: str = typer.Option(..., "--provider")) -> None:
    from .security import create_api_token

    token = create_api_token(name, "worker", provider)
    typer.secho(f"token created: {token['token']}", fg=typer.colors.GREEN)
    typer.echo("Store it now; it will not be shown again.")


if __name__ == "__main__":
    app()



