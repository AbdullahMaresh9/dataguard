"""Structured JSON-lines logging (ARCHITECTURE.md §14).

Policy: operational logs never contain cell values or file contents; those live only in the
workspace audit log. Log calls pass identifiers and counts. As a safety net the processor below
drops keys that commonly carry user data.
"""

from __future__ import annotations

import logging
import logging.handlers
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import structlog

_REDACTED_KEYS = frozenset(
    {"value", "old_value", "new_value", "cell", "cells", "row", "rows", "otp", "token", "secret"}
)


def _redact(_logger: Any, _name: str, event: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    for key in list(event):
        if key in _REDACTED_KEYS:
            event[key] = "[redacted]"
    return event


def configure_logging(log_dir: Path | None, level: str = "info", *, console: bool = True) -> None:
    """JSON lines to ``<log_dir>/app.jsonl`` (rotated daily, 14 days) and optionally stderr.
    Records from third-party stdlib loggers (uvicorn, alembic) go through the same JSON renderer."""
    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _redact,
    ]
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
    )
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_dg_handler", False):
            root.removeHandler(h)
            h.close()
    handlers: list[logging.Handler] = []
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.TimedRotatingFileHandler(
                log_dir / "app.jsonl", when="midnight", backupCount=14, encoding="utf-8", delay=True
            )
        )
    if console:
        handlers.append(logging.StreamHandler())
    for h in handlers:
        h.setFormatter(formatter)
        h._dg_handler = True  # type: ignore[attr-defined]
        root.addHandler(h)
    root.setLevel(level.upper())
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelNamesMapping()[level.upper()]),
        cache_logger_on_first_use=False,
    )
