"""Close a month: compare it with its plan, update envelopes and store monthly costs."""

from collections import Counter
from collections.abc import Collection, Iterable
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
    Assignment,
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
from app.services.transactions import spread_shares, transactions_in

# What a monthly cost comes from: a subscription or a spread expense, and its id.
type CostSource = tuple[AccrualSourceType, int]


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

    @property
    def left_over(self) -> int:
        """Planned income that was received, but not spent or set aside. May be negative."""
        spent = sum(category.actual for category in self.categories)
        set_aside = sum(e.added for e in self.envelopes) + sum(g.added for g in self.goals)
        return self.income_received - spent - set_aside


def require_open_month(session: Session, day: date) -> None:
    """A closed month is final, so nothing may be added to it or removed from it."""
    query = select(AllocationPlan).where(
        AllocationPlan.month == month_of(day), AllocationPlan.status == PlanStatus.closed
    )
    if session.scalars(query).one_or_none():
        raise ValueError(f"{month_of(day)} is closed")


def require_open_months(session: Session, transaction: Transaction) -> None:
    """An expense spread over months changes all of them, so all must be open."""
    for first_day, _ in spread_shares(transaction):
        require_open_month(session, first_day)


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
    accruals = _month_accruals(session, plan.month, subscriptions)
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
    plan.left_over_paise = summary.left_over
    plan.status = PlanStatus.closed


def is_category_spending(transaction: Transaction) -> bool:
    """An expense for this month only, not from an envelope or for a subscription."""
    return (
        transaction.direction == TxnDirection.outflow
        and transaction.envelope_id is None
        and transaction.subscription_id is None
        and transaction.spread_months is None
    )


def category_spending(
    session: Session,
    month: str,
    subscriptions: list[Subscription],
    until: date = date.max,
    always: Collection[CostSource] = (),
) -> Counter[int]:
    """What each category cost in a month, by category id. The month needs no plan.

    Payments made after `until` are left out, so a month can be shown as it stood on that day.
    Monthly costs from the sources in `always` count whatever day they were paid.
    """
    transactions = [t for t in transactions_in(session, month) if t.txn_date <= until]
    accruals = [
        accrual
        for accrual in _month_accruals(session, month, subscriptions)
        if _source(accrual) in always or _paid_on(session, accrual) <= until
    ]
    return _add_up(transactions, accruals)


def cost_sources(
    session: Session, month: str, subscriptions: list[Subscription]
) -> set[CostSource]:
    """The subscriptions and spread expenses that have a cost in a month."""
    return {_source(accrual) for accrual in _month_accruals(session, month, subscriptions)}


def _source(accrual: Accrual) -> CostSource:
    return accrual.source_type, accrual.source_id


def _paid_on(session: Session, accrual: Accrual) -> date:
    if accrual.source_type == AccrualSourceType.one_off:
        return session.get_one(Transaction, accrual.source_id).txn_date
    cycle = session.get_one(BillingCycle, accrual.billing_cycle_id)
    return cycle.paid_on or cycle.due_date


def _add_up(transactions: list[Transaction], accruals: list[Accrual]) -> Counter[int]:
    """Payments for several months count at their monthly cost, not when they were made."""
    spent: Counter[int] = Counter()
    for transaction in transactions:
        if is_category_spending(transaction):
            spent[transaction.category_id] += transaction.amount_paise
    for accrual in accruals:
        spent[accrual.category_id] += accrual.amount_paise
    return spent


def _month_accruals(
    session: Session, month: str, subscriptions: list[Subscription]
) -> list[Accrual]:
    """A closed month has them stored. For an open one they are worked out."""
    plan = find_plan(session, month)
    if plan and plan.status == PlanStatus.closed:
        return list(session.scalars(select(Accrual).where(Accrual.month == month)))
    return _subscription_accruals(subscriptions, month) + _spread_accruals(session, month)


def _spread_accruals(session: Session, month: str) -> list[Accrual]:
    """This month's share of every expense that is spread over months."""
    query = select(Transaction).where(Transaction.spread_months.is_not(None))
    return [
        Accrual(
            source_type=AccrualSourceType.one_off,
            source_id=transaction.id,
            category_id=transaction.category_id,
            month=month,
            amount_paise=share,
        )
        for transaction in session.scalars(query.order_by(Transaction.id))
        for first_day, share in spread_shares(transaction)
        if month_of(first_day) == month
    ]


def _subscription_accruals(subscriptions: Iterable[Subscription], month: str) -> list[Accrual]:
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
    planned = _planned(plan, PlanTargetType.category)
    actual = _add_up(transactions, accruals)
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
    """What this close and everything after it did to each balance. Nothing for an open month."""
    changes: Counter[int] = Counter()
    if plan.status != PlanStatus.closed:
        return changes
    closed = select(AllocationPlan).where(
        AllocationPlan.month >= plan.month, AllocationPlan.status == PlanStatus.closed
    )
    for closed_plan in session.scalars(closed):
        changes.update(_planned(closed_plan, PlanTargetType.envelope))
        changes.subtract(_envelope_spending(transactions_in(session, closed_plan.month)))
    assigned = select(Assignment).where(
        Assignment.after_month >= plan.month, Assignment.envelope_id.is_not(None)
    )
    for assignment in session.scalars(assigned):
        changes[assignment.envelope_id] += assignment.amount_paise
    return changes


def _goal_results(session: Session, plan: AllocationPlan) -> list[GoalResult]:
    planned = _planned(plan, PlanTargetType.goal)
    added: Counter[int] = Counter()
    # Money left over from closed months is not taken from this month's income.
    contributions = select(GoalContribution).where(
        GoalContribution.month == plan.month, GoalContribution.assignment_id.is_(None)
    )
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
