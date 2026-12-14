"""SQLite persistence and full-text memory retrieval."""
from __future__ import annotations

from tests.conftest import make_settings, run_client


def test_memory_survives_restart(tmp_path, workspace):
    settings = make_settings(tmp_path, workspace)
    with run_client(settings) as client:
        client.post("/api/chat", json={"message": "remember the word quasar"})
        client.put("/api/preferences", json={"key": "theme", "value": "dark"})
        client.post("/api/chat", json={"message": "list files in the workspace"})

    assert settings.database_path.exists()

    with run_client(settings) as client:
        messages = client.get("/api/messages").json()["messages"]
        contents = [item["content"] for item in messages]
        assert any("remember the word quasar" in content for content in contents)
        assert client.get("/api/preferences").json()["theme"] == "dark"

        events = client.get("/api/events/recent").json()["events"]
        assert any(event["kind"] == "system.ready" for event in events)
        assert any(event["kind"] == "approval.requested" for event in events)


def test_full_text_search(client):
    client.post("/api/chat", json={"message": "the nebula protocol uses argon"})
    response = client.get("/api/memory/search", params={"q": "nebula"})
    assert response.status_code == 200
    results = response.json()["results"]
    assert any("nebula protocol" in item["content"] for item in results)

    empty = client.get("/api/memory/search", params={"q": "nonexistentterm"}).json()
    assert empty["results"] == []


def test_preferences_roundtrip(client):
    response = client.put("/api/preferences", json={"key": "voice.enabled", "value": False})
    assert response.status_code == 200
    assert response.json()["value"] is False
    assert client.get("/api/preferences").json()["voice.enabled"] is False


def test_preference_key_validation(client):
    assert client.put("/api/preferences", json={"key": "bad key!", "value": 1}).status_code == 422


def test_events_are_persisted_with_payloads(client):
    body = client.post("/api/chat", json={"message": "list files in the workspace"}).json()
    events = client.get("/api/events/recent", params={"limit": 20}).json()["events"]
    requested = [event for event in events if event["kind"] == "approval.requested"]
    assert requested
    assert requested[-1]["payload"]["action"]["id"] == body["action"]["id"]

    approved = client.post(f"/api/actions/{body['action']['id']}/approve")
    assert approved.status_code == 200
    events = client.get("/api/events/recent", params={"limit": 20}).json()["events"]
    assert any(event["kind"] == "execution.succeeded" for event in events)
    assert any(event["kind"] == "execution.started" for event in events)


def test_conversation_ids_are_isolated(client):
    first = client.post("/api/chat", json={"message": "first thread", "conversation_id": "thread-one-123"}).json()
    assert first["conversation_id"] == "thread-one-123"
    second = client.post("/api/chat", json={"message": "second thread"}).json()
    assert second["conversation_id"] != "thread-one-123"
    assert len(second["conversation_id"]) >= 8
