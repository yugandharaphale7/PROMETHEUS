from __future__ import annotations


def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["app"] == "PROMETHEUS"
    assert body["provider_configured"] is False
    assert body["fts_enabled"] is True
    assert response.headers["cache-control"] == "no-store"


def test_status_reports_real_subsystems(client):
    response = client.get("/api/status")
    assert response.status_code == 200
    body = response.json()
    ids = [item["id"] for item in body["subsystems"]]
    assert ids == [
        "core",
        "memory",
        "reasoning",
        "computer",
        "research",
        "github",
        "voice",
        "automation",
        "security",
    ]
    states = {item["id"]: item["state"] for item in body["subsystems"]}
    assert states["core"] == "idle"
    assert states["reasoning"] == "unavailable"
    assert states["research"] == "unavailable"
    assert body["provider"]["configured"] is False
    assert body["app"]["status"] == "online"
    assert body["telemetry"]["cpu_count"] >= 1
    assert body["tools"][0]["name"] == "files.list_directory"


def test_frontend_and_assets_are_served(client):
    index = client.get("/")
    assert index.status_code == 200
    assert "PROMETHEUS" in index.text
    assert 'id="globe"' in index.text
    assert "/app.js" in index.text

    app_js = client.get("/app.js")
    assert app_js.status_code == 200
    assert "./globe.js" in app_js.text

    globe = client.get("/globe.js")
    assert globe.status_code == 200
    assert "three.module.min.js" in globe.text

    three = client.get("/vendor/three.module.min.js")
    assert three.status_code == 200
    assert len(three.content) > 100_000


def test_unknown_host_is_rejected(client):
    response = client.get("/api/health", headers={"host": "evil.example.com"})
    assert response.status_code == 421
    assert response.json()["detail"] == "Host not allowed."


def test_security_headers_present(client):
    response = client.get("/")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["referrer-policy"] == "no-referrer"
