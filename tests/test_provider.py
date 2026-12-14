"""Provider adapter behaviour against a real local HTTP endpoint."""
from __future__ import annotations

import json

from tests.conftest import FakeProvider, chat_payload, make_settings, run_client


def _settings(tmp_path, workspace, fake: FakeProvider, **overrides):
    return make_settings(
        tmp_path,
        workspace,
        api_base=fake.base_url,
        api_key="secret-test-key",
        model="test-model",
        **overrides,
    )


def test_configured_provider_reply_is_used(tmp_path, workspace):
    with FakeProvider(payload=chat_payload("Systems nominal.")) as fake:
        with run_client(_settings(tmp_path, workspace, fake)) as client:
            response = client.post("/api/chat", json={"message": "status?"})
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["reply"] == "Systems nominal."
            assert body["source"] == "provider"
            assert body["error"] is None
            assert body["provider"]["configured"] is True
            assert body["provider"]["model"] == "test-model"

            assert len(fake.requests) == 1
            request = fake.requests[0]
            assert request["path"] == "/v1/chat/completions"
            assert request["headers"]["Authorization"] == "Bearer secret-test-key"
            sent = json.loads(request["body"])
            assert sent["model"] == "test-model"
            assert sent["messages"][-1]["content"] == "status?"
            assert "files.list_directory" in sent["messages"][0]["content"]


def test_provider_can_propose_but_not_execute(tmp_path, workspace):
    payload = chat_payload(
        "I can list the workspace for you.",
        {"tool": "files.list_directory", "params": {"path": "."}},
    )
    with FakeProvider(payload=payload) as fake:
        with run_client(_settings(tmp_path, workspace, fake)) as client:
            body = client.post("/api/chat", json={"message": "what is here?"}).json()
            assert body["action"]["tool"] == "files.list_directory"
            assert body["action"]["status"] == "pending"
            assert client.get("/api/executions").json()["executions"] == []

            approved = client.post(f"/api/actions/{body['action']['id']}/approve")
            assert approved.status_code == 200
            assert "notes.txt" in approved.json()["output"]


def test_provider_unknown_tool_is_rejected(tmp_path, workspace):
    payload = chat_payload(
        "Deleting now.",
        {"tool": "files.delete_everything", "params": {"path": "."}},
    )
    with FakeProvider(payload=payload) as fake:
        with run_client(_settings(tmp_path, workspace, fake)) as client:
            body = client.post("/api/chat", json={"message": "delete it"}).json()
            assert body["action"] is None
            assert body["error"] == "action_rejected"
            assert "Unknown tool" in body["reply"]
            assert client.get("/api/approvals").json()["approvals"] == []


def test_provider_extra_parameters_are_rejected(tmp_path, workspace):
    payload = chat_payload(
        "Listing.",
        {"tool": "files.list_directory", "params": {"path": ".", "recursive": True}},
    )
    with FakeProvider(payload=payload) as fake:
        with run_client(_settings(tmp_path, workspace, fake)) as client:
            body = client.post("/api/chat", json={"message": "list"}).json()
            assert body["action"] is None
            assert "Unsupported parameter" in body["reply"]


def test_invalid_provider_response_is_reported_not_faked(tmp_path, workspace):
    with FakeProvider(payload=b'{"unexpected": true}') as fake:
        with run_client(_settings(tmp_path, workspace, fake)) as client:
            body = client.post("/api/chat", json={"message": "hello"}).json()
            assert body["source"] == "system"
            assert body["error"] == "provider_error"
            assert body["reply"].startswith("Provider error:")
            assert "no choices" in body["reply"]
            assert "secret-test-key" not in json.dumps(body)


def test_non_json_provider_response_is_reported(tmp_path, workspace):
    with FakeProvider(payload=b"<html>gateway</html>") as fake:
        with run_client(_settings(tmp_path, workspace, fake)) as client:
            body = client.post("/api/chat", json={"message": "hello"}).json()
            assert body["error"] == "provider_error"
            assert "non-JSON" in body["reply"]


def test_provider_http_error_is_reported(tmp_path, workspace):
    error_body = b'{"error": {"message": "invalid api key"}}'
    with FakeProvider(status=401, payload=error_body) as fake:
        with run_client(_settings(tmp_path, workspace, fake)) as client:
            body = client.post("/api/chat", json={"message": "hello"}).json()
            assert body["error"] == "provider_error"
            assert "HTTP 401" in body["reply"]
            assert "invalid api key" in body["reply"]
            status = client.get("/api/status").json()
            states = {item["id"]: item["state"] for item in status["subsystems"]}
            assert states["reasoning"] == "failed"


def test_provider_timeout_is_reported(tmp_path, workspace):
    with FakeProvider(payload=chat_payload("late"), delay=1.0) as fake:
        settings = _settings(tmp_path, workspace, fake, request_timeout_seconds=0.2)
        with run_client(settings) as client:
            body = client.post("/api/chat", json={"message": "hello"}).json()
            assert body["error"] == "provider_error"
            assert "did not respond" in body["reply"]


def test_missing_configuration_is_honest(client):
    body = client.post("/api/chat", json={"message": "explain quantum computing"}).json()
    assert body["source"] == "system"
    assert body["action"] is None
    assert "no provider is configured" in body["reply"]
    assert "PROMETHEUS_API_KEY" in body["reply"]
    assert body["provider"]["configured"] is False


def test_local_action_works_without_provider(client):
    body = client.post("/api/chat", json={"message": "list files in the workspace"}).json()
    assert body["source"] == "local"
    assert body["action"]["tool"] == "files.list_directory"


def test_api_key_is_never_exposed(tmp_path, workspace):
    with FakeProvider(payload=chat_payload("ok")) as fake:
        with run_client(_settings(tmp_path, workspace, fake)) as client:
            for path in ("/api/status", "/api/health", "/api/preferences"):
                assert "secret-test-key" not in client.get(path).text
