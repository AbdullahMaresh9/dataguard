"""Alembic environment for workspace.db. Always driven programmatically (migrations/runner.py)."""

from alembic import context

from app.infrastructure.database.models import exports as _exports  # noqa: F401 - registers tables
from app.infrastructure.database.models import files as _files  # noqa: F401 - registers tables
from app.infrastructure.database.models import matching as _matching  # noqa: F401 - registers tables
from app.infrastructure.database.models import quality as _quality  # noqa: F401 - registers tables
from app.infrastructure.database.models.workspace import WorkspaceBase

connection = context.config.attributes["connection"]
context.configure(
    connection=connection,
    target_metadata=WorkspaceBase.metadata,
    render_as_batch=True,  # SQLite ALTER limitations (ADR-026)
)
with context.begin_transaction():
    context.run_migrations()
