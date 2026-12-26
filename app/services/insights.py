"""What a month's numbers mean: the result, what changed, what is coming and what to do next."""

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.months import month_bounds, month_of
from app.models import AllocationPlan, BillingCycle, CycleStatus, Goal, PlanStatus, Subscription
from app.services.billing import add_months
from app.services.closing import (
    EnvelopeResult,
    MonthSummary,
    is_category_spending,
    summarise_month,
)
from app.services.goals import GoalForecast, forecast
from app.services.planning import find_plan
from app.services.transactions import transactions_in

# Only the biggest changes are worth reading.
MAX_CHANGES = 3
# Two months, so a large payment on the 1st is not announced on the day itself.
MONTHS_AHEAD = 2


@dataclass
class CategoryChange:
    name: str
    difference: int


@dataclass
class MonthInsights:
    """Amounts are in paise. Goals and payments are as they are today."""

    month: str
    is_closed: bool
    spent: int
    planned: int
    previous_month: str
    changes: list[CategoryChange]
    goals: list[tuple[Goal, GoalForecast]]
    large_payments: list[BillingCycle]
    unpaid_count: int
    short_envelopes: list[EnvelopeResult]


def month_insights(
    session: Session,
    plan: AllocationPlan,
    summary: MonthSummary,
    subscriptions: list[Subscription],
    today: date,
) -> MonthInsights:
    start, end = month_bounds(plan.month)
    previous_month = month_of(start - timedelta(days=1))
    goals = session.scalars(select(Goal).where(Goal.is_active).order_by(Goal.priority, Goal.name))
    return MonthInsights(
        month=plan.month,
        is_closed=plan.status == PlanStatus.closed,
        spent=sum(category.actual for category in summary.categories),
        planned=sum(category.planned for category in summary.categories),
        previous_month=previous_month,
        changes=_changes(summary, _actual_by_category(session, previous_month, subscriptions)),
        goals=[(goal, forecast(goal, today)) for goal in goals],
        large_payments=large_payments(subscriptions, end, add_months(end, MONTHS_AHEAD)),
        unpaid_count=len(summary.unpaid),
        short_envelopes=[
            e for e in summary.envelopes if e.balance < 0 and not e.envelope.allow_negative
        ],
    )


def large_payments(
    subscriptions: list[Subscription], start: date, end: date
) -> list[BillingCycle]:
    """Unpaid payments from start up to end that buy more than one month at once."""
    cycles = [
        cycle
        for subscription in subscriptions
        if subscription.coverage_months > 1
        for cycle in subscription.cycles
        if cycle.status == CycleStatus.upcoming and start <= cycle.due_date < end
    ]
    return sorted(cycles, key=lambda cycle: cycle.due_date)


def _actual_by_category(
    session: Session, month: str, subscriptions: list[Subscription]
) -> dict[str, int]:
    """Empty when the month has no saved plan or no recorded spending."""
    plan = find_plan(session, month)
    # Subscription costs appear by themselves, so they do not show that the month was recorded.
    if plan is None or not any(map(is_category_spending, transactions_in(session, month))):
        return {}
    return {c.name: c.actual for c in summarise_month(session, plan, subscriptions).categories}


def _changes(summary: MonthSummary, before: dict[str, int]) -> list[CategoryChange]:
    if not before:
        return []
    now = {category.name: category.actual for category in summary.categories}
    changes = [
        CategoryChange(name, now.get(name, 0) - before.get(name, 0))
        for name in sorted(now.keys() | before.keys())
    ]
    changed = [change for change in changes if change.difference]
    return sorted(changed, key=lambda change: abs(change.difference), reverse=True)[:MAX_CHANGES]
