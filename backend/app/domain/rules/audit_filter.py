"""Normalisation of audit-log filter bounds (API_CONTRACTS.md §12).

``at`` values are stored as ``YYYY-MM-DDTHH:MM:SS.mmmZ`` (UTC), so normalised bounds compare as
strings. A date-only ``to`` covers the whole day (exclusive bound = next midnight UTC); clients that
filter by a local day send full instants with an offset instead.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

from app.domain.entities.audit import AuditFilter
from app.domain.errors import ValidationFailedError

_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_EVENT = re.compile(r"^[a-z_]+(\.[a-z_]+)*(\.\*|\*)?$")


def _iso(value: datetime) -> str:
    v = value.astimezone(UTC)
    return v.strftime("%Y-%m-%dT%H:%M:%S.") + f"{v.microsecond // 1000:03d}Z"


def _parse(value: str, param: str) -> tuple[datetime, bool]:
    text = value.strip()
    try:
        if _DATE_ONLY.match(text):
            d = date.fromisoformat(text)
            return datetime(d.year, d.month, d.day, tzinfo=UTC), True
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationFailedError("invalid date", {"param": param}) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed, False


def build_filter(
    at_from: str | None,
    at_to: str | None,
    file_id: str | None,
    operation_id: str | None,
    event_type: str | None,
) -> AuditFilter:
    lower = upper = None
    if at_from:
        lower = _iso(_parse(at_from, "from")[0])
    if at_to:
        moment, date_only = _parse(at_to, "to")
        upper = _iso(moment + (timedelta(days=1) if date_only else timedelta(milliseconds=1)))
    if lower and upper and lower >= upper:
        raise ValidationFailedError("'from' must be before 'to'", {"param": "from"})
    if event_type and not _EVENT.match(event_type):
        raise ValidationFailedError("invalid event type", {"param": "eventType"})
    return AuditFilter(
        at_from=lower,
        at_before=upper,
        file_id=file_id or None,
        operation_id=operation_id or None,
        event_type=event_type or None,
    )
