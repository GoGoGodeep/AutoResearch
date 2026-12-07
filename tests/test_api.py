from fastapi.testclient import TestClient

from auto_research.api.app import create_app
from auto_research.db import query_one
from auto_research.security import create_user


def _client_and_csrf():
    client = TestClient(create_app())
    status = client.get("/api/setup/status").json()
    if status["needs_setup"]:
        r = client.post("/api/setup", json={"username": "apitest", "password": "test-password-123"})
    else:
        r = client.post("/api/auth/login", json={"username": "apitest", "password": "test-password-123"})
        if r.status_code != 200:
            # fall back to a direct user creation only for isolated test databases
            try:
                create_user("apitest2", "test-password-123")
            except Exception:
                pass
            r = client.post("/api/auth/login", json={"username": "apitest2", "password": "test-password-123"})
    assert r.status_code == 200, r.text
    return client, {"X-CSRF-Token": r.json()["csrf"]}


def test_auth_csrf_and_project_controls():
    client, headers = _client_and_csrf()
    assert client.get("/api/auth/me").json()["authenticated"] is True
    assert client.get("/api/projects").status_code == 200
    body = {
        "name": "API Test Project",
        "goal": {"objective": "test objective", "primary_metric": "macro_f1"},
        "config": {"demo": "rule_router"},
        "budget": {"max_experiments": 2, "max_agent_tasks": 0, "max_runtime_hours": 1},
    }
    assert client.post("/api/projects", json=body).status_code == 403
    r = client.post("/api/projects", json=body, headers=headers)
    assert r.status_code == 200, r.text
    pid = r.json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/actions/start", headers=headers)
    assert r.status_code == 200
    assert r.json()["project"]["state"] == "BASELINING"
    r = client.post(f"/api/projects/{pid}/actions/pause", headers=headers)
    assert r.status_code == 200
    r = client.post(f"/api/projects/{pid}/actions/stop", headers=headers)
    assert r.status_code == 200
    assert client.get("/api/audit").status_code == 200


def test_protected_routes_require_auth():
    client = TestClient(create_app())
    client.cookies.clear()
    for path in ["/api/projects", "/api/overview", "/api/tasks", "/api/tokens"]:
        assert client.get(path).status_code == 401


def test_no_path_traversal_in_artifacts():
    client, headers = _client_and_csrf()
    r = client.get("/api/artifacts/..%2F..%2Fwindows%2Fwin.ini/download")
    assert r.status_code in {404, 400}