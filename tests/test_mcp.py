import json

from fastapi.testclient import TestClient

from auto_research.api.app import create_app
from auto_research.artifacts import put_json
from auto_research.bridge.service import create_task
from auto_research.db import query_one
from auto_research.security import create_api_token


def _token(provider="workbuddy"):
    return create_api_token(f"mcp-{provider}", "worker", provider)["token"]


def test_mcp_claim_submit_and_idempotency():
    token = _token()
    headers = {"Authorization": f"Bearer {token}"}
    project = query_one("SELECT * FROM projects LIMIT 1")
    task = create_task(project["id"], role="worker_selftest", provider="workbuddy", mode="manual",
                       objective="nonce test", test_nonce="nonce-xyz")
    with TestClient(create_app()) as client:
        def rpc(method, params=None, rid=1):
            body = {"jsonrpc": "2.0", "id": rid, "method": method}
            if params is not None:
                body["params"] = params
            return client.post("/api/bridge/mcp", json=body, headers=headers).json()

        assert rpc("initialize")["result"]["protocolVersion"]
        tools = rpc("tools/list")["result"]["tools"]
        assert {t["name"] for t in tools} >= {"claim_task", "submit_result", "read_artifact"}
        claimed = rpc("tools/call", {"name": "claim_task", "arguments": {"task_id": task["task_id"]}})
        payload = json.loads(claimed["result"]["content"][0]["text"])
        lease = payload["task"]["lease"]
        result = {"task_id": task["task_id"], "status": "completed", "summary": "done",
                  "structured_result": {"nonce": "nonce-xyz", "echo": "ok"}}
        first = rpc("tools/call", {"name": "submit_result", "arguments": {
            "task_id": task["task_id"], "lease_id": lease["lease_id"], "result": result}})
        text = first["result"]["content"][0]["text"]
        assert '"passed": true' in text
        duplicate = rpc("tools/call", {"name": "submit_result", "arguments": {
            "task_id": task["task_id"], "lease_id": lease["lease_id"], "result": result}})
        assert "duplicate" in duplicate["result"]["content"][0]["text"]


def test_mcp_rejects_holdout_artifact():
    token = _token("qwen_work")
    headers = {"Authorization": f"Bearer {token}"}
    project = query_one("SELECT * FROM projects LIMIT 1")
    art = put_json({"secret": "holdout"}, kind="holdout_result", project_id=project["id"])
    task = create_task(project["id"], role="worker_selftest", provider="qwen_work", mode="manual",
                       objective="artifact test")
    with TestClient(create_app()) as client:
        claimed = client.post("/api/bridge/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "claim_task", "arguments": {"task_id": task["task_id"]}},
        }).json()
        payload = json.loads(claimed["result"]["content"][0]["text"])
        lease = payload["task"]["lease"]
        res = client.post("/api/bridge/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "read_artifact", "arguments": {"task_id": task["task_id"], "artifact_id": art["id"]}},
        }).json()
        assert res["result"]["isError"] is True
        assert "holdout" in res["result"]["content"][0]["text"].lower()