"""Envelope spending that a monthly close has not taken off the balance yet."""

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.months import month_of
from app.models import AllocationPlan, PlanStatus, Transaction


def spent_since_close(session: Session) -> Counter[int]:
    """Paise spent from each envelope, by envelope id, in months that are still open."""
    closed_months = set(
        session.scalars(
            select(AllocationPlan.month).where(AllocationPlan.status == PlanStatus.closed)
        )
    )
    spent: Counter[int] = Counter()
    query = select(Transaction).where(Transaction.envelope_id.is_not(None))
    for transaction in session.scalars(query):
        if month_of(transaction.txn_date) not in closed_months:
            spent[transaction.envelope_id] += transaction.amount_paise
    return spent
