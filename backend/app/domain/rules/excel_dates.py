"""Excel serial dates ↔ ISO-8601 (EXCEL_PRESERVATION.md §8).

* 1900 system: serial 1 = 1900-01-01 and serial 60 is the fictitious 1900-02-29 (Lotus bug kept by
  Excel); from 61 on, days are counted from 1899-12-30.
* 1904 system (``date1904``): serial 0 = 1904-01-01.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

_EPOCH_1900 = datetime(1899, 12, 30)
_EPOCH_1900_EARLY = datetime(1899, 12, 31)
_EPOCH_1904 = datetime(1904, 1, 1)
FAKE_LEAP_DAY = "1900-02-29"
MAX_SERIAL = 2958465  # 9999-12-31
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?)?$")
_TIME = re.compile(r"^(\d{2}):(\d{2})(?::(\d{2}))?$")


def serial_to_iso(serial_text: str, date1904: bool) -> str | None:
    """ISO text for a serial, or None when the value cannot be a date (negative, too large)."""
    try:
        value = Decimal(serial_text)
    except InvalidOperation:
        return None
    if value < 0 or value > MAX_SERIAL:
        return None
    days = int(value)
    frac = value - days
    seconds = int((frac * 86400).quantize(Decimal(1)))
    if seconds >= 86400:
        days, seconds = days + 1, 0
    if days == 0 and not date1904:
        if seconds == 0:
            return None  # serial 0 in the 1900 system is "1900-01-00": treat as a number
        return _fmt_time(seconds)
    if date1904:
        base = _EPOCH_1904 + timedelta(days=days)
    elif days == 60:
        return FAKE_LEAP_DAY if seconds == 0 else f"{FAKE_LEAP_DAY}T{_fmt_time(seconds)}"
    elif days < 60:
        base = _EPOCH_1900_EARLY + timedelta(days=days)
    else:
        base = _EPOCH_1900 + timedelta(days=days)
    if seconds == 0:
        return base.date().isoformat()
    return f"{base.date().isoformat()}T{_fmt_time(seconds)}"


def _fmt_time(seconds: int) -> str:
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def iso_to_serial(iso: str, date1904: bool) -> str:
    """Inverse of ``serial_to_iso``. Raises ValueError for text that is not an ISO date/time."""
    iso = iso.strip()
    if iso == FAKE_LEAP_DAY and not date1904:
        return "60"
    t = _TIME.match(iso)
    if t:
        secs = int(t.group(1)) * 3600 + int(t.group(2)) * 60 + int(t.group(3) or 0)
        if secs >= 86400:
            raise ValueError(iso)
        return _fraction_text(Decimal(secs) / Decimal(86400))
    m = _ISO.match(iso)
    if not m:
        raise ValueError(iso)
    d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    secs = int(m.group(4) or 0) * 3600 + int(m.group(5) or 0) * 60 + int(m.group(6) or 0)
    dt = datetime(d.year, d.month, d.day)
    if date1904:
        days = (dt - _EPOCH_1904).days
    else:
        days = (dt - _EPOCH_1900).days
        if days < 61:  # before 1900-03-01: account for the fictitious leap day
            days = (dt - _EPOCH_1900_EARLY).days
    if days < 0 or days > MAX_SERIAL:
        raise ValueError(iso)
    if secs == 0:
        return str(days)
    return _fraction_text(Decimal(days) + Decimal(secs) / Decimal(86400))


def _fraction_text(value: Decimal) -> str:
    # 15 significant digits is what Excel stores/display-rounds to.
    text = format(value.quantize(Decimal("1e-10")).normalize(), "f")
    return text if "." in text or "E" not in text else str(float(value))
