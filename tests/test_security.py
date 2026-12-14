"""The approval workflow is the security boundary; these tests attack it."""
from __future__ import annotations

from tests.conftest import make_settings, run_client

LIST_MESSAGE = "list files in the workspace"


def _propose(client, message: str = LIST_MESSAGE) -> dict:
    response = client.post("/api/chat", json={"message": message})
    assert response.status_code == 200, response.text
    return response.json()


def test_preparation_does_not_execute(client):
    body = _propose(client)
    assert body["action"] is not None
    assert body["action"]["tool"] == "files.list_directory"
    assert body["action"]["status"] == "pending"
    assert body["action"]["scope"]
    assert body["action"]["consequences"]
    assert "notes.txt" not in body["reply"]
    assert client.get("/api/executions").json()["executions"] == []
    pending = client.get("/api/approvals").json()["approvals"]
    assert [item["id"] for item in pending] == [body["action"]["id"]]
    status = client.get("/api/status").json()
    states = {item["id"]: item["state"] for item in status["subsystems"]}
    assert states["computer"] == "waiting"


def test_approval_executes_exactly_the_proposed_action(client):
    action = _propose(client)["action"]
    response = client.post(f"/api/actions/{action['id']}/approve")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "success"
    assert result["tool"] == "files.list_directory"
    assert "notes.txt" in result["output"]
    assert "projects/" in result["output"]

    executions = client.get("/api/executions").json()["executions"]
    assert len(executions) == 1
    assert executions[0]["approval_id"] == action["id"]
    assert executions[0]["status"] == "success"
    assert client.get("/api/approvals").json()["approvals"] == []


def test_approval_is_single_use(client):
    action = _propose(client)["action"]
    first = client.post(f"/api/actions/{action['id']}/approve")
    assert first.status_code == 200
    second = client.post(f"/api/actions/{action['id']}/approve")
    assert second.status_code == 409
    assert "already been used" in second.json()["detail"]
    assert len(client.get("/api/executions").json()["executions"]) == 1


def test_denied_action_never_executes(client):
    action = _propose(client)["action"]
    denied = client.post(f"/api/actions/{action['id']}/deny")
    assert denied.status_code == 200
    assert denied.json()["status"] == "denied"

    approve = client.post(f"/api/actions/{action['id']}/approve")
    assert approve.status_code == 409
    assert client.get("/api/executions").json()["executions"] == []
    status = client.get("/api/status").json()
    states = {item["id"]: item["state"] for item in status["subsystems"]}
    assert states["computer"] == "idle"


def test_expired_approval_fails(tmp_path, workspace):
    settings = make_settings(tmp_path, workspace, approval_ttl_seconds=0)
    with run_client(settings) as client:
        action = _propose(client)["action"]
        response = client.post(f"/api/actions/{action['id']}/approve")
        assert response.status_code == 410
        assert "expired" in response.json()["detail"].lower()
        assert client.get("/api/executions").json()["executions"] == []


def test_unknown_approval_id_is_not_found(client):
    response = client.post("/api/actions/not-a-real-token/approve")
    assert response.status_code == 404


def test_tampered_approval_is_rejected(client):
    action = _propose(client)["action"]
    db = client.app.state.db
    with db.connect() as conn:
        conn.execute(
            "UPDATE approvals SET params = ? WHERE id = ?",
            ('{"path":".."}', action["id"]),
        )
    response = client.post(f"/api/actions/{action['id']}/approve")
    assert response.status_code == 409
    assert "integrity" in response.json()["detail"].lower()
    assert client.get("/api/executions").json()["executions"] == []


def test_path_escape_is_rejected_before_approval(client):
    body = _propose(client, 'list files in "../"')
    assert body["action"] is None
    assert body["error"] == "action_rejected"
    assert "Action rejected" in body["reply"]
    assert client.get("/api/approvals").json()["approvals"] == []

    absolute = _propose(client, 'list files in "/etc"')
    assert absolute["action"] is None
    assert "Absolute paths" in absolute["reply"]


def test_tokens_are_bound_to_their_own_action(client):
    first = _propose(client)["action"]
    second = _propose(client, 'list files in "projects"')["action"]
    assert first["id"] != second["id"]

    response = client.post(f"/api/actions/{second['id']}/approve")
    assert response.status_code == 200
    result = response.json()
    assert result["action_id"] == second["id"]
    assert "alpha.md" in result["output"]

    # The first approval is untouched and still pending.
    pending = client.get("/api/approvals").json()["approvals"]
    assert [item["id"] for item in pending] == [first["id"]]


def test_blank_message_is_rejected(client):
    assert client.post("/api/chat", json={"message": "   "}).status_code == 422
    assert client.post("/api/chat", json={"message": ""}).status_code == 422


def test_expired_approvals_leave_the_pending_list(tmp_path, workspace):
    settings = make_settings(tmp_path, workspace, approval_ttl_seconds=0)
    with run_client(settings) as client:
        action = _propose(client)["action"]
        assert client.get("/api/approvals").json()["approvals"] == []
        assert client.get("/api/status").json()["pending_approvals"] == []
        stored = client.app.state.db.get_approval(action["id"])
        assert stored["status"] == "expired"


def test_pending_approval_survives_restart_and_marks_computer_waiting(tmp_path, workspace):
    settings = make_settings(tmp_path, workspace)
    with run_client(settings) as client:
        action = _propose(client)["action"]

    with run_client(settings) as client:
        status = client.get("/api/status").json()
        assert [item["id"] for item in status["pending_approvals"]] == [action["id"]]
        states = {item["id"]: item["state"] for item in status["subsystems"]}
        assert states["computer"] == "waiting"
