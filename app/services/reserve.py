"""The reserve: your savings, apart from goals and investments.

Every closed month adds what it left over. It pays large expenses, goals and new investments.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.money import format_inr
from app.models import Account, AccountType, ReserveEntry, Transaction


@dataclass
class ReserveStep:
    """One entry, and what the reserve held after it."""

    entry: ReserveEntry
    balance: int


def reserve_balance(session: Session, day: date = date.max) -> int:
    """What the reserve held at the end of a day. Negative when months used more than it had."""
    query = select(func.sum(ReserveEntry.amount_paise)).where(ReserveEntry.entry_date <= day)
    return int(session.scalar(query) or 0)


def reserve_history(session: Session) -> list[ReserveStep]:
    """How the reserve was built, oldest entry first."""
    steps = []
    balance = 0
    query = select(ReserveEntry).order_by(ReserveEntry.entry_date, ReserveEntry.id)
    for entry in session.scalars(query):
        balance += entry.amount_paise
        steps.append(ReserveStep(entry, balance))
    return steps


def add_to_reserve(
    session: Session, amount_paise: int, day: date, note: str | None
) -> ReserveEntry:
    entry = ReserveEntry(entry_date=day, amount_paise=amount_paise, note=note)
    session.add(entry)
    return entry


def take_from_reserve(
    session: Session, amount_paise: int, day: date, note: str | None = None
) -> ReserveEntry:
    held = reserve_balance(session)
    if amount_paise > held:
        raise ValueError(f"the reserve holds {format_inr(held)}, which is not enough")
    return add_to_reserve(session, -amount_paise, day, note)


def pay_from_reserve(session: Session, expense: Transaction) -> None:
    """The expense then counts for the reserve and not for the month's plan."""
    account = session.get_one(Account, expense.account_id)
    if account.type == AccountType.broker:
        raise ValueError(
            f"{account.name} is an investment, and its money is not part of the reserve. "
            "Choose the account of your bank"
        )
    entry = take_from_reserve(session, expense.amount_paise, expense.txn_date)
    entry.transaction = expense


def correct_reserve(session: Session, held_paise: int, day: date, note: str) -> None:
    """Make the reserve hold this much. The difference is kept in its history with the reason."""
    if not note.strip():
        raise ValueError("say why the reserve changed")
    difference = held_paise - reserve_balance(session)
    if difference == 0:
        raise ValueError(f"the reserve already holds {format_inr(held_paise)}")
    add_to_reserve(session, difference, day, note.strip())
