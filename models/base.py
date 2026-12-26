from __future__ import annotations

import enum
import re
from datetime import datetime

from sqlalchemy import (
    DateTime,
    MetaData,
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "dbo"

# Explicit names for every constraint, so Alembic autogenerate produces
# stable migrations instead of anonymous constraint churn.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}

MONTH_REGEX = r"^[0-9]{4}-(0[1-9]|1[0-2])$"


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA, naming_convention=NAMING_CONVENTION)


def fk(target: str) -> str:
    """Schema-qualify a foreign key target: fk('accounts.id')."""
    return f"{SCHEMA}.{target}"


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def enum_col(py_enum: type[enum.Enum], **kwargs):
    """A VARCHAR-backed enum column with a named CHECK constraint."""
    return mapped_column(
        SAEnum(
            py_enum,
            name=_snake(py_enum.__name__),
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=lambda obj: [e.value for e in obj],
        ),
        **kwargs,
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
