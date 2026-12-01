"""catalog.db initial schema: workspace registry and application settings (Phase 2).

Revision ID: c0001
Revises:
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workspace_registry",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("root_relpath", sa.String(), nullable=False),
        sa.Column("schema_revision", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("last_opened_at", sa.String(), nullable=True),
        sa.CheckConstraint("status IN ('active','archived')", name="ck_workspace_registry_status"),
        sa.PrimaryKeyConstraint("id", name="pk_workspace_registry"),
        sa.UniqueConstraint("root_relpath", name="uq_workspace_registry_root_relpath"),
    )
    op.create_index(
        "ux_workspace_registry_name_active",
        "workspace_registry",
        ["name"],
        unique=True,
        sqlite_where=sa.text("status <> 'archived'"),
    )
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("value_json", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.CheckConstraint("json_valid(value_json)", name="ck_app_settings_value_json_valid"),
        sa.PrimaryKeyConstraint("key", name="pk_app_settings"),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
    op.drop_index("ux_workspace_registry_name_active", table_name="workspace_registry")
    op.drop_table("workspace_registry")
