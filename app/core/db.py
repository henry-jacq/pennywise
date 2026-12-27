"""Database engine, sessions and setup."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema

from app.core.config import settings
from app.models import SCHEMA

ALEMBIC_INI = Path(__file__).parents[2] / "alembic.ini"
OUT_OF_DATE = "Your database needs an update. Run: pennywise db init"

engine = create_engine(settings["DB_URL"])
SessionLocal = sessionmaker(engine)


def init_db() -> None:
    """Create the schema if needed, then apply every pending migration."""
    # Alembic keeps its version table in this schema, so it must exist first.
    with engine.begin() as connection:
        connection.execute(CreateSchema(SCHEMA, if_not_exists=True))
    command.upgrade(Config(ALEMBIC_INI), "head")


def needs_update() -> bool:
    """Whether the tables were made by another version of the code, or do not exist yet."""
    with engine.connect() as connection:
        options = {"version_table_schema": SCHEMA}
        tables = MigrationContext.configure(connection, opts=options).get_current_revision()
    return tables != ScriptDirectory.from_config(Config(ALEMBIC_INI)).get_current_head()
