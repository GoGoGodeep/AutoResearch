from __future__ import annotations

from fastapi.testclient import TestClient

from auto_research import db
from auto_research.api.app import create_app
from auto_research.security import create_user


def _client_and_csrf():
    client = TestClient(create_app())
    status = client.get("/api/setup/status").json()
    if status["needs_setup"]:
        r = client.post("/api/setup", json={"username": "deladmin", "password": "test-password-123"})
    else:
        r = client.post("/api/auth/login", json={"username": "deladmin", "password": "test-password-123"})
        if r.status_code != 200:
            try:
                create_user("deladmin", "test-password-123")
            except Exception:
                pass
            r = client.post("/api/auth/login", json={"username": "deladmin", "password": "test-password-123"})
    assert r.status_code == 200, r.text
    return client, {"X-CSRF-Token": r.json()["csrf"]}


def _draft(client, headers, name: str) -> str:
    r = client.post("/api/builder/drafts", json={
        "name": name, "research_type": "algorithm_optimization", "creation_mode": "expert",
    }, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["builder"]["project"]["id"]


def test_project_delete_is_recoverable_recycle_bin():
    client, headers = _client_and_csrf()
    pid = _draft(client, headers, "Delete Me")
    r = client.delete(f"/api/projects/{pid}", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["deleted"] is True
    assert body["recoverable"] is True
    assert body["project"]["archived"] is True

    visible = client.get("/api/projects?include_archived=0", headers=headers).json()["projects"]
    assert not any(p["id"] == pid for p in visible)
    archived = client.get("/api/projects?include_archived=1", headers=headers).json()["projects"]
    assert any(p["id"] == pid and p["archived"] for p in archived)
    # Evidence and the project row are preserved.
    assert client.get(f"/api/projects/{pid}", headers=headers).status_code == 200

    r = client.post(f"/api/projects/{pid}/restore", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["restored"] is True
    visible = client.get("/api/projects?include_archived=0", headers=headers).json()["projects"]
    assert any(p["id"] == pid for p in visible)


def test_active_project_cannot_be_deleted():
    client, headers = _client_and_csrf()
    pid = _draft(client, headers, "Active Delete Guard")
    db.execute("UPDATE projects SET state='RUNNING' WHERE id=?", (pid,))
    r = client.delete(f"/api/projects/{pid}", headers=headers)
    assert r.status_code == 409
    assert "停止" in r.text or "运行中" in r.text
    row = db.query_one("SELECT archived FROM projects WHERE id=?", (pid,))
    assert row["archived"] == 0