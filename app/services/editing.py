"""Change details of things that already exist."""

from datetime import date
from enum import Enum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, Envelope, ExpenseCategory, Goal, IncomeSource
from app.services.lookup import find_by_name


def change[Named: (Account, Envelope, ExpenseCategory, Goal, IncomeSource)](
    session: Session,
    model: type[Named],
    name: str,
    /,  # so that `name` can also be one of the changes
    **changes: str | int | bool | date | Enum | None,
) -> Named:
    """Set the given columns and leave out those that are None."""
    given = {column: value for column, value in changes.items() if value is not None}
    if not given:
        raise ValueError("give at least one thing to change. See the options with --help")
    row = find_by_name(session, model, name)
    if "name" in given:
        given["name"] = _free_name(session, model, str(given["name"]), row.id)
    for column, value in given.items():
        setattr(row, column, value)
    return row


def _free_name[Named: (Account, Envelope, ExpenseCategory, Goal, IncomeSource)](
    session: Session, model: type[Named], name: str, own_id: int
) -> str:
    name = name.strip()
    longest = model.__table__.c.name.type.length
    if not 1 <= len(name) <= longest:
        raise ValueError(f"a name needs 1 to {longest} characters")
    if session.scalar(select(model.id).where(model.name == name, model.id != own_id)):
        raise ValueError(f"{name!r} already exists")
    return name
