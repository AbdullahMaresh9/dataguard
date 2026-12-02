"""Application settings in catalog.db (``app_settings``: key → JSON value)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import delete

from app.infrastructure.clock_ids import utc_now_iso
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.models.catalog import AppSettingRow


class SqliteAppSettings:
    def __init__(self, catalog: SqliteDatabase) -> None:
        self._db = catalog

    def get(self, key: str) -> Any | None:
        with self._db.read() as s:
            row = s.get(AppSettingRow, key)
            return None if row is None else json.loads(row.value_json)

    def set(self, key: str, value: Any | None) -> None:
        with self._db.write() as s:
            if value is None:
                s.execute(delete(AppSettingRow).where(AppSettingRow.key == key))
                return
            row = s.get(AppSettingRow, key)
            data = json.dumps(value, ensure_ascii=False)
            if row is None:
                s.add(AppSettingRow(key=key, value_json=data, updated_at=utc_now_iso()))
            else:
                row.value_json = data
                row.updated_at = utc_now_iso()
