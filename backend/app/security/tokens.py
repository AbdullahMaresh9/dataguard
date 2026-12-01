"""Per-run secrets (ADR-017 §4, ADR-035).

* OTP: 256-bit, single use, consumed by ``GET /auth/bootstrap?otp=`` (expires after a few minutes).
* Session: 256-bit token in the ``dg_session`` cookie (HttpOnly, SameSite=Strict), memory only —
  a server restart invalidates every session.
* CSRF: 256-bit per session, delivered in the readable ``dg_csrf`` cookie and required in the
  ``X-DataGuard-CSRF`` header of every state-changing request (compared with the server copy).
* Launcher secret: written only to the single-instance lock file, lets a second launch ask the
  running instance for a fresh OTP. Anyone able to read it can already read the data directory
  (ADR-017 §8), so it adds no new exposure.
"""

from __future__ import annotations

import hmac
import secrets
import threading
import time
from dataclasses import dataclass

SESSION_COOKIE = "dg_session"
CSRF_COOKIE = "dg_csrf"
CSRF_HEADER = "X-DataGuard-CSRF"
LAUNCHER_HEADER = "X-DataGuard-Launcher"
OTP_TTL_SECONDS = 300.0
_MAX_PENDING_OTPS = 8


def new_token() -> str:
    return secrets.token_urlsafe(32)  # 256 bits


@dataclass(frozen=True, slots=True)
class SessionTokens:
    session: str
    csrf: str


class SessionAuthority:
    def __init__(self, launcher_secret: str | None = None) -> None:
        self._lock = threading.Lock()
        self._otps: dict[str, float] = {}
        self._sessions: dict[str, str] = {}  # session -> csrf
        self.launcher_secret = launcher_secret or new_token()

    def issue_otp(self) -> str:
        otp = new_token()
        now = time.monotonic()
        with self._lock:
            self._otps = {k: exp for k, exp in self._otps.items() if exp > now}
            while len(self._otps) >= _MAX_PENDING_OTPS:
                self._otps.pop(next(iter(self._otps)))
            self._otps[otp] = now + OTP_TTL_SECONDS
        return otp

    def consume_otp(self, otp: str) -> SessionTokens | None:
        now = time.monotonic()
        with self._lock:
            match = next((k for k in self._otps if hmac.compare_digest(k, otp)), None)
            if match is None:
                return None
            expires = self._otps.pop(match)  # single use, even if expired
            if expires <= now:
                return None
            tokens = SessionTokens(session=new_token(), csrf=new_token())
            self._sessions[tokens.session] = tokens.csrf
            return tokens

    def csrf_for(self, session: str | None) -> str | None:
        if not session:
            return None
        with self._lock:
            for known, csrf in self._sessions.items():
                if hmac.compare_digest(known, session):
                    return csrf
        return None

    def check_launcher_secret(self, value: str | None) -> bool:
        return bool(value) and hmac.compare_digest(self.launcher_secret, value or "")
