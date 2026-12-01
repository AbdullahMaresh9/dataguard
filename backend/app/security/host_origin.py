"""Host and Origin allowlists (ADR-017 §2-3) — DNS-rebinding and cross-site request protection."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True, slots=True)
class OriginPolicy:
    allowed_hosts: frozenset[str]
    allowed_origins: frozenset[str]

    @classmethod
    def for_port(cls, port: int, extra_origins: tuple[str, ...] = ()) -> OriginPolicy:
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origins = {f"http://{h}" for h in hosts}
        origins.update(o.rstrip("/").lower() for o in extra_origins)
        return cls(frozenset(hosts), frozenset(origins))

    def host_allowed(self, host: str | None) -> bool:
        return bool(host) and (host or "").lower() in self.allowed_hosts

    def origin_allowed(self, origin: str | None, sec_fetch_site: str | None) -> bool:
        """Origin must be in the allowlist when present. Browsers always send Origin on unsafe
        cross-origin requests; when it is absent we additionally reject explicit cross-site fetches."""
        if origin is not None:
            if origin == "null":
                return False
            parts = urlsplit(origin)
            return f"{parts.scheme}://{parts.netloc}".lower() in self.allowed_origins
        return sec_fetch_site in (None, "same-origin", "none")
