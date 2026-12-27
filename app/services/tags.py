"""Label transactions, such as everything that belongs to one trip."""

from dataclasses import dataclass

from sqlalchemy import any_, literal, select
from sqlalchemy.orm import Session

from app.models import Transaction, TxnDirection


@dataclass
class TagTotal:
    name: str
    count: int = 0
    spent: int = 0


def add_tags(transaction: Transaction, tags: list[str]) -> None:
    # A new list each time, because SQLAlchemy does not notice changes inside the old one.
    transaction.tags = sorted({*(transaction.tags or []), *tags})


def remove_tags(transaction: Transaction, tags: list[str]) -> None:
    current = set(transaction.tags or [])
    missing = [tag for tag in tags if tag not in current]
    if missing:
        raise ValueError(f"transaction {transaction.id} has no tag {', '.join(missing)}")
    transaction.tags = sorted(current - set(tags)) or None


def tagged_transactions(session: Session, tag: str) -> list[Transaction]:
    query = (
        select(Transaction)
        .where(literal(tag) == any_(Transaction.tags))
        .order_by(Transaction.txn_date, Transaction.id)
    )
    return list(session.scalars(query))


def tag_totals(session: Session) -> list[TagTotal]:
    """Every tag in use. Only money spent is added up, not income or transfers."""
    totals: dict[str, TagTotal] = {}
    for transaction in session.scalars(select(Transaction).where(Transaction.tags.is_not(None))):
        for tag in transaction.tags:
            total = totals.setdefault(tag, TagTotal(tag))
            total.count += 1
            if transaction.direction == TxnDirection.outflow:
                total.spent += transaction.amount_paise
    return sorted(totals.values(), key=lambda total: total.name)
