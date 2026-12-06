import json

from auto_research.bridge.service import cancel_task, create_task, import_result
from auto_research.db import query_one


def test_cancelled_task_rejects_late_result():
    project = query_one("SELECT * FROM projects LIMIT 1")
    task = create_task(project["id"], role="worker_selftest", provider="doubao_work", mode="manual",
                       objective="cancel test", test_nonce="c1")
    cancel_task(task["task_id"], by="test")
    try:
        import_result(task["task_id"], {
            "task_id": task["task_id"], "status": "completed", "summary": "late",
            "structured_result": {"nonce": "c1"},
        })
        raised = False
    except ValueError:
        raised = True
    assert raised
    assert query_one("SELECT state FROM agent_tasks WHERE id=?", (task["task_id"],))["state"] == "CANCELLED"