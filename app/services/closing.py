"""Close a month: compare it with its plan, update envelopes and store monthly costs."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.money import format_inr
from app.core.months import month_bounds, month_of
from app.models import (
    Accrual,
    AccrualSourceType,
    AllocationPlan,
    AllocationPolicy,
    BillingCycle,
    CycleStatus,
    Envelope,
    ExpenseCategory,
    Goal,
    GoalContribution,
    PlanStatus,
    PlanTargetType,
    Subscription,
    Transaction,
    TxnDirection,
)
from app.services.billing import monthly_shares
from app.services.planning import find_plan
from app.services.transactions import transactions_in


@dataclass
class CategoryResult:
    name: str
    planned: int
    actual: int


@dataclass
class EnvelopeResult:
    envelope: Envelope
    opening: int
    added: int
    spent: int

    @property
    def balance(self) -> int:
        return self.opening + self.added - self.spent


@dataclass
class GoalResult:
    name: str
    planned: int
    added: int


@dataclass
class MonthSummary:
    """Amounts are in paise."""

    income_planned: int
    income_received: int
    flexible_received: int
    categories: list[CategoryResult]
    envelopes: list[EnvelopeResult]
    goals: list[GoalResult]
    unpaid: list[BillingCycle]
    accruals: list[Accrual]


def require_open_month(session: Session, day: date) -> None:
    """A closed month is final, so nothing may be added to it or removed from it."""
    query = select(AllocationPlan).where(
        AllocationPlan.month == month_of(day), AllocationPlan.status == PlanStatus.closed
    )
    if session.scalars(query).one_or_none():
        raise ValueError(f"{month_of(day)} is closed")


def finished_plan(session: Session, month: str, today: date) -> AllocationPlan:
    """The plan of a month that is over, whether it is closed or not."""
    if today < month_bounds(month)[1]:
        raise ValueError(f"{month} is not over yet")
    plan = find_plan(session, month)
    if plan is None:
        raise ValueError(f"{month} has no saved plan. Add one with: pennywise plan save FILE")
    return plan


def plan_to_close(session: Session, month: str, today: date) -> AllocationPlan:
    plan = finished_plan(session, month, today)
    if plan.status == PlanStatus.closed:
        raise ValueError(f"{month} is closed")
    return plan


def summarise_month(
    session: Session, plan: AllocationPlan, subscriptions: list[Subscription]
) -> MonthSummary:
    """A closed month keeps its final numbers, whatever happened since."""
    transactions = transactions_in(session, plan.month)
    if plan.status == PlanStatus.closed:
        accruals = list(session.scalars(select(Accrual).where(Accrual.month == plan.month)))
    else:
        accruals = _accruals(subscriptions, plan.month)
    received = _income_received(transactions)
    return MonthSummary(
        income_planned=plan.allocatable_income_paise,
        income_received=received[AllocationPolicy.allocated],
        flexible_received=received[AllocationPolicy.flexible],
        categories=_category_results(session, plan, transactions, accruals),
        envelopes=_envelope_results(session, plan, transactions),
        goals=_goal_results(session, plan),
        unpaid=_unpaid_before(subscriptions, month_bounds(plan.month)[1]),
        accruals=accruals,
    )


def close_month(session: Session, plan: AllocationPlan, summary: MonthSummary) -> None:
    for result in summary.envelopes:
        if result.balance < 0 and not result.envelope.allow_negative:
            raise ValueError(
                f"envelope {result.envelope.name!r} is short by {format_inr(-result.balance)}. "
                "Give it more in the plan and save the plan again"
            )
    for result in summary.envelopes:
        result.envelope.current_balance_paise = result.balance
    session.add_all(summary.accruals)
    plan.flexible_income_paise = summary.flexible_received
    plan.status = PlanStatus.closed


def is_category_spending(transaction: Transaction) -> bool:
    """An expense that is not paid from an envelope or for a subscription."""
    return (
        transaction.direction == TxnDirection.outflow
        and transaction.envelope_id is None
        and transaction.subscription_id is None
    )


def _accruals(subscriptions: Iterable[Subscription], month: str) -> list[Accrual]:
    """This month's share of every paid cycle. An unpaid cycle has not bought anything yet."""
    return [
        Accrual(
            source_type=AccrualSourceType.subscription,
            source_id=subscription.id,
            billing_cycle_id=cycle.id,
            category_id=subscription.category_id,
            month=month,
            amount_paise=share,
        )
        for subscription in subscriptions
        for cycle in subscription.cycles
        if cycle.status == CycleStatus.paid
        for first_day, share in monthly_shares(cycle)
        if month_of(first_day) == month
    ]


def _income_received(transactions: list[Transaction]) -> Counter[AllocationPolicy]:
    received: Counter[AllocationPolicy] = Counter()
    for transaction in transactions:
        if transaction.income_source:
            received[transaction.income_source.allocation_policy] += transaction.amount_paise
    return received


def _category_results(
    session: Session,
    plan: AllocationPlan,
    transactions: list[Transaction],
    accruals: list[Accrual],
) -> list[CategoryResult]:
    """Subscriptions count at their monthly cost, not when the lump payment was made."""
    planned = _planned(plan, PlanTargetType.category)
    actual: Counter[int] = Counter()
    for transaction in transactions:
        if is_category_spending(transaction):
            actual[transaction.category_id] += transaction.amount_paise
    for accrual in accruals:
        actual[accrual.category_id] += accrual.amount_paise

    categories = session.scalars(select(ExpenseCategory).order_by(ExpenseCategory.name))
    return [
        CategoryResult(category.name, planned.get(category.id, 0), actual[category.id])
        for category in categories
        if category.id in planned or actual[category.id]
    ]


def _envelope_results(
    session: Session, plan: AllocationPlan, transactions: list[Transaction]
) -> list[EnvelopeResult]:
    planned = _planned(plan, PlanTargetType.envelope)
    spent = _envelope_spending(transactions)
    closed_since = _envelope_changes_since(session, plan)
    return [
        EnvelopeResult(
            envelope,
            opening=envelope.current_balance_paise - closed_since[envelope.id],
            added=planned.get(envelope.id, 0),
            spent=spent[envelope.id],
        )
        for envelope in session.scalars(select(Envelope).order_by(Envelope.name))
        if envelope.id in planned or spent[envelope.id]
    ]


def _envelope_spending(transactions: Iterable[Transaction]) -> Counter[int]:
    spent: Counter[int] = Counter()
    for transaction in transactions:
        if transaction.envelope_id:
            spent[transaction.envelope_id] += transaction.amount_paise
    return spent


def _envelope_changes_since(session: Session, plan: AllocationPlan) -> Counter[int]:
    """What closing this month and later ones did to each balance. Nothing for an open month."""
    changes: Counter[int] = Counter()
    if plan.status != PlanStatus.closed:
        return changes
    closed = select(AllocationPlan).where(
        AllocationPlan.month >= plan.month, AllocationPlan.status == PlanStatus.closed
    )
    for closed_plan in session.scalars(closed):
        changes.update(_planned(closed_plan, PlanTargetType.envelope))
        changes.subtract(_envelope_spending(transactions_in(session, closed_plan.month)))
    return changes


def _goal_results(session: Session, plan: AllocationPlan) -> list[GoalResult]:
    planned = _planned(plan, PlanTargetType.goal)
    added: Counter[int] = Counter()
    contributions = select(GoalContribution).where(GoalContribution.month == plan.month)
    for contribution in session.scalars(contributions):
        added[contribution.goal_id] += contribution.amount_paise
    return [
        GoalResult(goal.name, planned.get(goal.id, 0), added[goal.id])
        for goal in session.scalars(select(Goal).order_by(Goal.name))
        if goal.id in planned or added[goal.id]
    ]


def _planned(plan: AllocationPlan, target_type: PlanTargetType) -> dict[int, int]:
    return {
        line.target_id: line.amount_paise
        for line in plan.lines
        if line.target_type == target_type
    }


def _unpaid_before(subscriptions: Iterable[Subscription], end: date) -> list[BillingCycle]:
    return [
        cycle
        for subscription in subscriptions
        for cycle in subscription.cycles
        if cycle.status == CycleStatus.upcoming and cycle.due_date < end
    ]
