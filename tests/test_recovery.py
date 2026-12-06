import json

from auto_research import db
from auto_research.config import new_id, now_iso
from auto_research.research.engine import Engine


def test_worker_recovery_marks_interrupted_and_reconciles():
    pid = new_id("prj")
    bid = new_id("br")
    exp = new_id("exp")
    run = new_id("run")
    now = now_iso()
    with db.tx() as conn:
        conn.execute(
            """INSERT INTO projects(id,name,description,state,phase,goal_json,config_json,budget_json,routing_json,
               baseline_json,final_json,current_branch_id,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (pid, "Recovery Test", "", "EXECUTING", "running_experiment", "{}", "{}", "{}", "{}", "{}", "{}", bid, now, now),
        )
        conn.execute("INSERT INTO branches(id,project_id,name,state,is_primary,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                     (bid, pid, "primary", "active", 1, now, now))
        conn.execute(
            """INSERT INTO experiment_plans(id,project_id,branch_id,name,control_json,treatment_json,variables_json,
               metrics_json,seeds_json,budget_json,allowed_paths_json,status,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (exp, pid, bid, "interrupted", "{}", "{}", "{}", "{}", "[]", "{}", "[]", "planned", now),
        )
        conn.execute(
            """INSERT INTO experiment_runs(id,project_id,experiment_id,attempt,state,config_json,command,workspace,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (run, pid, exp, 1, "running", "{}", "test", "", now),
        )
    engine = Engine(once=True)
    engine.start()
    try:
        project = db.query_one("SELECT state,phase FROM projects WHERE id=?", (pid,))
        assert project["state"] == "RUNNING"
        row = db.query_one("SELECT state,error_class FROM experiment_runs WHERE id=?", (run,))
        assert row["state"] == "interrupted"
        assert row["error_class"] == "worker_restart"
        warnings = db.query("SELECT * FROM events WHERE project_id=? AND type='SYSTEM_WARNING'", (pid,))
        assert warnings
    finally:
        engine.stop()