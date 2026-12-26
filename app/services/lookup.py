"""Find rows by the names people type."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, Envelope, ExpenseCategory, Goal, IncomeSource, Subscription


def find_by_name[
    Named: (Account, Envelope, ExpenseCategory, Goal, IncomeSource, Subscription)
](session: Session, model: type[Named], name: str) -> Named:
    row = session.scalars(select(model).where(model.name == name)).one_or_none()
    if row is None:
        known = ", ".join(session.scalars(select(model.name).order_by(model.name)))
        raise ValueError(f"{name!r} not found. Known: {known or 'none'}")
    return row
