"""Alembic environment for catalog.db. Always driven programmatically (migrations/runner.py)."""

from alembic import context

from app.infrastructure.database.models.catalog import CatalogBase

connection = context.config.attributes["connection"]
context.configure(
    connection=connection,
    target_metadata=CatalogBase.metadata,
    render_as_batch=True,  # SQLite ALTER limitations (ADR-026)
)
with context.begin_transaction():
    context.run_migrations()
