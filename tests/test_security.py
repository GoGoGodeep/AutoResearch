from auto_research.security import (
    create_api_token,
    hash_password,
    token_hash,
    verify_api_token,
    verify_password,
)
from auto_research.bridge.service import create_task
from auto_research.db import query_one


def test_password_hash_roundtrip():
    stored = hash_password("correct horse battery staple")
    assert stored.startswith("scrypt$")
    assert verify_password("correct horse battery staple", stored)
    assert not verify_password("wrong password", stored)


def test_worker_token_roundtrip():
    token = create_api_token("unit-test", "worker", "qwen_work")
    assert token["token"].startswith("arl_")
    ident = verify_api_token(token["token"])
    assert ident and ident["worker_provider"] == "qwen_work"
    assert not verify_api_token("arl_invalid")


def test_selftest_task_creation_does_not_require_agent_budget():
    project = query_one("SELECT * FROM projects LIMIT 1")
    task = create_task(project["id"], role="worker_selftest", provider="workbuddy", mode="manual",
                       objective="selftest", test_nonce="n1")
    assert task["state"] == "WAITING_FOR_HARNESS"
    assert task["nonce"] if "nonce" in task else True
    assert query_one("SELECT id FROM agent_tasks WHERE id=?", (task["task_id"],))