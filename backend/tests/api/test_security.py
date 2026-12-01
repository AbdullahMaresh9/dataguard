"""P2 exit criteria: wrong Host / wrong Origin / no cookie / no CSRF ⇒ rejected; OTP is single use."""

import time

import pytest
from fastapi.testclient import TestClient

from app.security import tokens
from app.security.tokens import CSRF_HEADER, LAUNCHER_HEADER, SessionAuthority
from tests.conftest import BASE_URL

API = "/api/v1/workspaces"


def test_health_is_public(anon_client: TestClient) -> None:
    assert anon_client.get("/api/v1/system/health").status_code == 200


def test_wrong_host_rejected_even_when_signed_in(client: TestClient) -> None:
    for host in ("evil.example", "127.0.0.1:9999", "localhost", "192.168.1.5:8765"):
        r = client.get(API, headers={"Host": host})
        assert r.status_code == 403 and r.json()["code"] == "HOST_NOT_ALLOWED", host
    assert client.get(API, headers={"Host": "localhost:8765"}).status_code == 200


def test_wrong_origin_rejected(client: TestClient) -> None:
    for origin in ("http://evil.example", "null", "http://127.0.0.1:9999", "https://127.0.0.1:8765"):
        r = client.post(API, json={"name": "x"}, headers={"Origin": origin})
        assert r.status_code == 403 and r.json()["code"] == "ORIGIN_NOT_ALLOWED", origin


def test_cross_site_fetch_without_origin_rejected(client: TestClient) -> None:
    del client.headers["Origin"]
    r = client.post(API, json={"name": "x"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.json()["code"] == "ORIGIN_NOT_ALLOWED"


def test_no_cookie_unauthorized(anon_client: TestClient) -> None:
    r = anon_client.get(API)
    assert r.status_code == 401 and r.json()["code"] == "UNAUTHORIZED"
    assert r.headers["content-type"] == "application/problem+json"
    assert anon_client.get("/api/v1/system/info").status_code == 401


def test_forged_cookie_unauthorized(anon_client: TestClient) -> None:
    anon_client.cookies.set("dg_session", "forged")
    assert anon_client.get(API).status_code == 401


def test_missing_or_wrong_csrf_rejected(client: TestClient) -> None:
    good = client.headers.pop(CSRF_HEADER)
    r = client.post(API, json={"name": "x"})
    assert r.status_code == 403 and r.json()["code"] == "CSRF_FAILED"
    wrong = good[:-1] + ("B" if good.endswith("A") else "A")
    r = client.post(API, json={"name": "x"}, headers={CSRF_HEADER: wrong})
    assert r.status_code == 403
    assert client.get(API).status_code == 200  # safe methods need the cookie only
    assert client.post(API, json={"name": "x"}, headers={CSRF_HEADER: good}).status_code == 201


def test_otp_is_single_use(anon_client: TestClient, authority: SessionAuthority) -> None:
    otp = authority.issue_otp()
    first = anon_client.get("/auth/bootstrap", params={"otp": otp})
    assert first.status_code == 303 and first.headers["location"] == "/"
    cookies = first.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith("dg_session="))
    assert "HttpOnly" in session_cookie and "SameSite=strict" in session_cookie
    anon_client.cookies.clear()
    second = anon_client.get("/auth/bootstrap", params={"otp": otp})
    assert second.status_code == 401 and second.json()["code"] == "UNAUTHORIZED"


def test_expired_otp_rejected(
    anon_client: TestClient, authority: SessionAuthority, monkeypatch: pytest.MonkeyPatch
) -> None:
    otp = authority.issue_otp()
    real = time.monotonic
    monkeypatch.setattr(tokens.time, "monotonic", lambda: real() + tokens.OTP_TTL_SECONDS + 1)
    assert anon_client.get("/auth/bootstrap", params={"otp": otp}).status_code == 401


def test_security_headers_and_request_id(anon_client: TestClient) -> None:
    r = anon_client.get("/api/v1/system/health")
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
    assert r.headers["x-content-type-options"] == "nosniff"
    assert len(r.headers["x-request-id"]) == 26
    rejected = anon_client.get(API, headers={"Host": "evil"})
    assert rejected.json()["traceId"] == rejected.headers["x-request-id"]


def test_launcher_otp_requires_lock_file_secret(anon_client: TestClient, authority: SessionAuthority) -> None:
    url = "/api/v1/auth/launcher-otp"
    assert anon_client.post(url).status_code == 401
    assert anon_client.post(url, headers={LAUNCHER_HEADER: "wrong"}).status_code == 401
    r = anon_client.post(url, headers={LAUNCHER_HEADER: authority.launcher_secret})
    assert r.status_code == 200
    assert anon_client.get("/auth/bootstrap", params={"otp": r.json()["otp"]}).status_code == 303


def test_unhandled_error_is_problem_without_details(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = client.app.state.container.workspaces  # type: ignore[attr-defined]

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("value=سري")

    monkeypatch.setattr(svc, "list", boom)
    r = client.get(API)
    assert r.status_code == 500 and r.json()["code"] == "INTERNAL_ERROR"
    assert "سري" not in r.text and r.headers["x-request-id"]


def test_dev_origin_allowed_only_when_configured(tmp_path: object) -> None:
    from pathlib import Path

    from app.core.config import Settings
    from app.main import create_app

    auth = SessionAuthority()
    settings = Settings(
        mode="test", data_dir=Path(str(tmp_path)) / "d", web_dist_dir=None, dev_origin="http://127.0.0.1:5173"
    )
    with TestClient(create_app(settings, auth=auth), base_url=BASE_URL) as c:
        c.get("/auth/bootstrap", params={"otp": auth.issue_otp()}, follow_redirects=False)
        headers = {CSRF_HEADER: c.cookies["dg_csrf"], "Origin": "http://127.0.0.1:5173"}
        assert c.post(API, json={"name": "x"}, headers=headers).status_code == 201
