from fastapi.testclient import TestClient


def test_health_reports_ready(client: TestClient) -> None:
    r = client.get("/api/v1/system/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "version": "0.1.0"}


def test_info_uses_camel_case_and_reports_loopback(client: TestClient) -> None:
    body = client.get("/api/v1/system/info").json()
    assert set(body) == {
        "appVersion",
        "apiVersion",
        "mode",
        "bindHost",
        "pythonVersion",
        "platform",
        "sqlite",
        "dataDir",
    }
    assert body["bindHost"] == "127.0.0.1"
    assert body["apiVersion"] == "v1"
    assert body["mode"] == "test"
    assert set(body["sqlite"]) == {"version", "fts5", "jsonFunctions"}
    assert isinstance(body["sqlite"]["fts5"], bool)


def test_docs_ui_disabled_because_it_loads_cdn_assets(client: TestClient) -> None:
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404


def test_openapi_is_served_locally(client: TestClient) -> None:
    spec = client.get("/api/v1/openapi.json").json()
    assert "/api/v1/system/health" in spec["paths"]
    assert spec["paths"]["/api/v1/system/health"]["get"]["operationId"] == "getHealth"
