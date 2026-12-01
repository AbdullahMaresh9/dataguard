"""catalog.db (DATABASE.md §2). Tables are added in the phase that first needs them."""

from __future__ import annotations

from sqlalchemy import Index, String, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.infrastructure.database.models.base import enum_check, json_check, new_metadata

WORKSPACE_STATUSES = ("active", "archived")


class CatalogBase(DeclarativeBase):
    metadata = new_metadata()


class WorkspaceRegistryRow(CatalogBase):
    __tablename__ = "workspace_registry"
    __table_args__ = (
        enum_check("status", WORKSPACE_STATUSES, "status"),
        # A name may be reused only by archived workspaces.
        Index(
            "ux_workspace_registry_name_active",
            "name",
            unique=True,
            sqlite_where=text("status <> 'archived'"),
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    root_relpath: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    schema_revision: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    last_opened_at: Mapped[str | None] = mapped_column(String, nullable=True)


class AppSettingRow(CatalogBase):
    __tablename__ = "app_settings"
    __table_args__ = (json_check("value_json", "value_json_valid"),)

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value_json: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
