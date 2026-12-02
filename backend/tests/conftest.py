from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.security.tokens import CSRF_COOKIE, CSRF_HEADER, SessionAuthority

BASE_URL = "http://127.0.0.1:8765"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        mode="test", data_dir=tmp_path / "data", web_dist_dir=None, export_dir=tmp_path / "exports"
    )


@pytest.fixture
def authority() -> SessionAuthority:
    return SessionAuthority()


@pytest.fixture
def anon_client(settings: Settings, authority: SessionAuthority) -> Iterator[TestClient]:
    """No session: exercises the security middleware. Lifespan (databases) is started."""
    with TestClient(create_app(settings, auth=authority), base_url=BASE_URL, follow_redirects=False) as c:
        yield c


@pytest.fixture
def client(anon_client: TestClient, authority: SessionAuthority) -> TestClient:
    """Signed in through the real flow: OTP → /auth/bootstrap → cookies; CSRF header on every request.
    There is no test-only bypass of the security middleware."""
    resp = anon_client.get("/auth/bootstrap", params={"otp": authority.issue_otp()})
    assert resp.status_code == 303, resp.text
    anon_client.headers[CSRF_HEADER] = anon_client.cookies[CSRF_COOKIE]
    anon_client.headers["Origin"] = BASE_URL
    return anon_client
