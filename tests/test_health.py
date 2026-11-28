def test_health_ok(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.get_json()
    assert body["status"] == "ok"
    assert body["gemini_api_key_configured"] is False


def test_health_reports_database_ok(client):
    assert client.get("/api/health").get_json()["database"] == "ok"


def test_health_never_exposes_api_key(app):
    app.config["GEMINI_API_KEY"] = "super-secret-key"
    res = app.test_client().get("/api/health")
    assert "super-secret-key" not in res.get_data(as_text=True)
    assert res.get_json()["gemini_api_key_configured"] is True


def test_unknown_route_returns_json_404(client):
    res = client.get("/does-not-exist")
    assert res.status_code == 404
    assert res.get_json()["error"]["code"] == 404