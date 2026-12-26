"""Runs migrations against the engine configured in app/core/db.py."""

from alembic import context

from app.core.db import engine
from app.models import SCHEMA, Base


def include_name(
    name: str | None, type_: str, parent_names: dict[str, str | None]
) -> bool:
    """Compare only our own schema, whatever else the database holds."""
    return type_ != "schema" or name == SCHEMA


with engine.connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        include_schemas=True,
        include_name=include_name,
        version_table_schema=SCHEMA,
    )
    with context.begin_transaction():
        context.run_migrations()
