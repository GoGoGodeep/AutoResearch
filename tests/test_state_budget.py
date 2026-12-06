import pytest

from auto_research import budget, db
from auto_research.config import now_iso
from auto_research.state import PROJECT_TRANSITIONS, can_project, set_project_state


def test_illegal_transition_rejected():
    p = db.query_one("SELECT * FROM projects LIMIT 1")
    with db.tx() as conn:
        with pytest.raises(ValueError):
            set_project_state(conn, p["id"], "COMPLETED")


def test_stop_force_allowed_from_active():
    p = db.query_one("SELECT * FROM projects LIMIT 1")
    if p["state"] in {"COMPLETED", "STOPPED", "FAILED"}:
        pytest.skip("project already terminal")
    with db.tx() as conn:
        set_project_state(conn, p["id"], "STOPPED")
    assert db.query_one("SELECT state FROM projects WHERE id=?", (p["id"],))["state"] == "STOPPED"


def test_budget_status_shape():
    p = db.query_one("SELECT * FROM projects LIMIT 1")
    status = budget.budget_status(p)
    assert set(status["limits"]) >= {"max_experiments", "max_agent_tasks", "max_runtime_hours"}
    assert status["experiments_used"] >= 0