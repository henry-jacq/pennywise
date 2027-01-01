"""Income, spending and savings over time, and how they compare with before."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.months import month_bounds, month_of
from app.models import ExpenseCategory, Subscription, Transaction, TxnDirection
from app.services.accounts import account_values
from app.services.billing import add_months
from app.services.closing import (
    CostSource,
    category_spending,
    cost_sources,
    is_category_spending,
)
from app.services.reserve import ReserveStep, reserve_balance
from app.services.savings import goal_progress, savings_overview
from app.services.transactions import transactions_in


@dataclass
class MonthTotal:
    month: str
    received: int
    spent: int


@dataclass
class Change:
    """An amount now and before. `before` is None when nothing is known about it."""

    now: int
    before: int | None


@dataclass
class MonthChange:
    """A month next to the one before it, with the most expensive category first."""

    received: Change
    spent: Change
    by_category: list[tuple[str, Change]]


def month_totals(
    session: Session, subscriptions: list[Subscription], today: date, count: int
) -> list[MonthTotal]:
    """The last months, oldest first. Spending from the reserve is not included."""
    months = [month_of(add_months(today, -offset)) for offset in reversed(range(count))]
    return [
        MonthTotal(
            month=month,
            received=_received(transactions_in(session, month)),
            spent=sum(category_spending(session, month, subscriptions).values()),
        )
        for month in months
    ]


def spending_by_category(
    session: Session,
    subscriptions: list[Subscription],
    month: str,
    until: date = date.max,
    always: Collection[CostSource] = (),
) -> list[tuple[str, int]]:
    """Category names with what they cost, most expensive first. See `category_spending`."""
    spent = category_spending(session, month, subscriptions, until, always)
    names = {category.id: category.name for category in session.scalars(select(ExpenseCategory))}
    rows = [(names[category_id], amount) for category_id, amount in spent.items() if amount]
    return sorted(rows, key=lambda row: row[1], reverse=True)


def end_of_last_month(today: date) -> date:
    return today.replace(day=1) - timedelta(days=1)


def compare_month(
    session: Session, subscriptions: list[Subscription], month: str, today: date
) -> MonthChange:
    """A running month is compared with the same days of the month before, others with all of it."""
    month_before = month_of(end_of_last_month(month_bounds(month)[0]))
    until = add_months(today, -1) if month == month_of(today) else date.max
    earlier = [t for t in transactions_in(session, month_before) if t.txn_date <= until]
    received = _received(transactions_in(session, month))
    spent = dict(spending_by_category(session, subscriptions, month))
    # Subscription costs appear by themselves, so they do not show that the month was recorded.
    if not any(map(is_category_spending, earlier)):
        return MonthChange(
            received=Change(received, _received(earlier) or None),
            spent=Change(sum(spent.values()), None),
            by_category=[(name, Change(amount, None)) for name, amount in spent.items()],
        )

    # A bill paid a few days earlier than last month is not extra spending.
    paid_now = cost_sources(session, month, subscriptions)
    spent_before = dict(
        spending_by_category(session, subscriptions, month_before, until, paid_now)
    )
    return MonthChange(
        received=Change(received, _received(earlier)),
        spent=Change(sum(spent.values()), sum(spent_before.values())),
        by_category=[
            (name, Change(spent.get(name, 0), spent_before.get(name, 0)))
            for name in spent | spent_before
        ],
    )


def account_value_changes(session: Session, today: date) -> dict[int, Change]:
    """What each account is worth, next to the end of last month, by account id."""
    before = account_values(session, end_of_last_month(today))
    return {
        account_id: Change(value, before[account_id])
        for account_id, value in account_values(session, today).items()
    }


def goal_changes(session: Session, today: date) -> dict[int, Change]:
    """What each active goal holds, next to the end of last month, by goal id."""
    before = {p.goal.id: p.saved for p in goal_progress(session, end_of_last_month(today))}
    return {
        p.goal.id: Change(p.saved, before[p.goal.id]) for p in goal_progress(session, today)
    }


def reserve_change(session: Session, today: date) -> Change:
    """What the reserve holds, next to the end of last month."""
    before = reserve_balance(session, end_of_last_month(today))
    return Change(reserve_balance(session, today), before)


def reserve_by_day(history: list[ReserveStep], today: date) -> dict[date, int]:
    """What the reserve held at the end of each day it changed, and what it holds today."""
    held = {step.entry.entry_date: step.balance for step in history}
    if held and today > max(held):
        held[today] = history[-1].balance
    return held


def savings_change(session: Session, today: date) -> Change:
    """The reserve, emergency fund and investments together, next to the end of last month."""
    before = savings_overview(session, end_of_last_month(today))
    return Change(savings_overview(session, today).total, before.total)


def monthly_cost_change(subscription: Subscription, today: date) -> Change:
    """The monthly cost next to a month ago, or to the first price when that is newer."""
    now = subscription.monthly_accrual_paise(today)
    month_ago = add_months(today, -1)
    first_day = min((price.effective_from for price in subscription.prices), default=today)
    if first_day > month_ago and len(subscription.prices) == 1:
        return Change(now, None)
    return Change(now, subscription.monthly_accrual_paise(max(month_ago, first_day)))


def total_change(changes: Iterable[Change]) -> Change:
    """All of them together. One without an earlier amount counts as unchanged."""
    changes = list(changes)
    return Change(
        now=sum(change.now for change in changes),
        before=sum(change.now if change.before is None else change.before for change in changes),
    )


def _received(transactions: Iterable[Transaction]) -> int:
    return sum(t.amount_paise for t in transactions if t.direction == TxnDirection.inflow)
