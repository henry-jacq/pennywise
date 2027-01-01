"""Copy all data to a JSON file and back. The tables themselves come from the migrations."""

import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError, create_model, model_validator
from sqlalchemy import ARRAY, Table, delete, func, insert, select
from sqlalchemy.orm import Session

from app.models import Base, SyncState, Valuation
from app.services.envelope_upgrade import move_envelopes_to_reserve

# Tables that others refer to come first, so rows can be added in this order.
TABLES = [table for table in Base.metadata.sorted_tables if table is not SyncState.__table__]
# Files made before these tables existed do not have them, and can still be loaded.
NEWER_TABLES = {Valuation.__table__}


def _row_model(table: Table) -> type[BaseModel]:
    """Checks one row. An optional column may be missing, as in a file from an older version."""
    fields = {}
    for column in table.columns:
        is_list = isinstance(column.type, ARRAY)
        column_type = list[str] if is_list else column.type.python_type
        fields[column.name] = (column_type | None, None) if column.nullable else (column_type, ...)
    return create_model(table.name, __config__=ConfigDict(extra="forbid"), **fields)


class _AnyVersion(BaseModel):
    """Also accepts files from before the reserve existed."""

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def replace_envelopes(cls, data: object) -> object:
        is_old = isinstance(data, dict) and "envelopes" in data
        return move_envelopes_to_reserve(data) if is_old else data


DataFile = create_model(
    "DataFile",
    __base__=_AnyVersion,
    **{
        table.name: (list[_row_model(table)], [] if table in NEWER_TABLES else ...)
        for table in TABLES
    },
)


def export_data(session: Session) -> BaseModel:
    return DataFile.model_validate(
        {
            table.name: [
                dict(row) for row in session.execute(select(table).order_by(table.c.id)).mappings()
            ]
            for table in TABLES
        }
    )


def import_data(session: Session, data: BaseModel) -> int:
    """Add every row and return how many. Only an empty database is accepted."""
    for table in TABLES:
        if session.scalar(select(func.count()).select_from(table)):
            raise ValueError(f"the database already has data in {table.name}. Use an empty one")

    added = 0
    for table in TABLES:
        rows = [row.model_dump() for row in getattr(data, table.name)]
        if rows:
            session.execute(insert(table), rows)
            _continue_ids(session, table)
        added += len(rows)
    return added


def has_data(session: Session) -> bool:
    return any(session.scalar(select(func.count()).select_from(table)) for table in TABLES)


def clear_data(session: Session) -> None:
    for table in reversed(TABLES):
        session.execute(delete(table))


def write_file(path: Path, data: BaseModel) -> None:
    """Only the current user may read the file. An existing one is never replaced."""

    def open_private(name: str, flags: int) -> int:
        return os.open(name, flags, mode=0o600)

    with open(path, "x", encoding="utf-8", opener=open_private) as file:
        file.write(data.model_dump_json(indent=2))


def read_file[Content: BaseModel](path: Path, content: type[Content] = DataFile) -> Content:
    try:
        return content.model_validate_json(path.read_bytes())
    except ValidationError as error:
        first = error.errors()[0]
        location = ".".join(str(part) for part in first["loc"]) or "file"
        raise ValueError(
            f"{path} cannot be read by this version of Pennywise. {location}: {first['msg']}"
        ) from None


def _continue_ids(session: Session, table: Table) -> None:
    """Imported rows keep their ids, so new ones must start after the highest."""
    sequence = func.pg_get_serial_sequence(table.fullname, "id")
    session.execute(select(func.setval(sequence, select(func.max(table.c.id)).scalar_subquery())))
