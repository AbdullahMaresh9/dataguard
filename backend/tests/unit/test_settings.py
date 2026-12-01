import pytest
from pydantic import ValidationError

from app.core.config import LOOPBACK_HOST, Settings


def test_default_host_is_ipv4_loopback() -> None:
    assert Settings().host == LOOPBACK_HOST == "127.0.0.1"


@pytest.mark.parametrize("bad_host", ["0.0.0.0", "localhost", "::", "192.168.1.10"])  # noqa: S104
def test_non_loopback_host_is_rejected(monkeypatch: pytest.MonkeyPatch, bad_host: str) -> None:
    monkeypatch.setenv("DG_HOST", bad_host)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("port", [0, 80, 1023, 70000])
def test_privileged_or_invalid_ports_rejected(port: int) -> None:
    with pytest.raises(ValidationError):
        Settings(port=port)
