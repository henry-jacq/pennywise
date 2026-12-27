"""Income and spending over several months, for graphs."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.months import month_of
from app.models import ExpenseCategory, Subscription, TxnDirection
from app.services.billing import add_months
from app.services.closing import category_spending
from app.services.transactions import transactions_in


@dataclass
class MonthTotal:
    month: str
    received: int
    spent: int


def month_totals(
    session: Session, subscriptions: list[Subscription], today: date, count: int
) -> list[MonthTotal]:
    """The last months, oldest first. Spending from envelopes is not included."""
    months = [month_of(add_months(today, -offset)) for offset in reversed(range(count))]
    return [
        MonthTotal(
            month=month,
            received=sum(
                transaction.amount_paise
                for transaction in transactions_in(session, month)
                if transaction.direction == TxnDirection.inflow
            ),
            spent=sum(category_spending(session, month, subscriptions).values()),
        )
        for month in months
    ]


def spending_by_category(
    session: Session, subscriptions: list[Subscription], month: str
) -> list[tuple[str, int]]:
    """Category names with what they cost, most expensive first."""
    spent = category_spending(session, month, subscriptions)
    names = {category.id: category.name for category in session.scalars(select(ExpenseCategory))}
    rows = [(names[category_id], amount) for category_id, amount in spent.items() if amount]
    return sorted(rows, key=lambda row: row[1], reverse=True)
