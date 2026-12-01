"""Run the backend: ``python -m app``. Always binds to 127.0.0.1 (ADR-017)."""

import uvicorn

from app.core.config import get_settings
from app.main import create_app


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        server_header=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
