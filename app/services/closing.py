"""Close a month: compare it with its plan, store its costs and add what is left to the reserve."""

from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.months import month_bounds, month_of
from app.models import (
    Account,
    AccountType,
    Accrual,
    AccrualSourceType,
    AllocationPlan,
    AllocationPolicy,
    BillingCycle,
    CycleStatus,
    ExpenseCategory,
    Goal,
    GoalContribution,
    PlanStatus,
    PlanTargetType,
    ReserveEntry,
    Subscription,
    Transaction,
    TxnDirection,
)
from app.services.accounts import account_changes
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
class SetAside:
    """Money kept instead of spent: added to a goal or an investment."""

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
    goals: list[SetAside]
    investments: list[SetAside]
    reserve_planned: int
    # What the month leaves over, which the close adds to the reserve. May be negative.
    reserve_added: int
    # Expenses that were already paid from the reserve, so they are in no category here.
    reserve_spent: int
    unpaid: list[BillingCycle]
    accruals: list[Accrual]


def require_open_month(session: Session, day: date) -> None:
    """A closed month is final, so nothing may be added to it or removed from it."""
    query = select(AllocationPlan).where(
        AllocationPlan.month == month_of(day), AllocationPlan.status == PlanStatus.closed
    )
    if session.scalars(query).one_or_none():
        raise ValueError(f"{month_of(day)} is closed")


def require_open_months(session: Session, transaction: Transaction) -> None:
    """A cost for several months changes all of them, so all must be open."""
    shares = spread_shares(transaction)
    cycle = transaction.billing_cycle
    if cycle and cycle.subscription.investment_id is None:
        shares += monthly_shares(cycle)
    for first_day, _ in shares:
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
    categories = _category_results(session, plan, transactions, accruals)
    contributions = _contributions(session, plan.month)
    invested = _invested(session, transactions)
    to_goals = sum(c.amount_paise for c in contributions if c.transaction_id is None)
    left_over = (
        received.total() - sum(c.actual for c in categories) - to_goals - invested.total()
    )
    is_closed = plan.status == PlanStatus.closed
    return MonthSummary(
        income_planned=plan.allocatable_income_paise,
        income_received=received[AllocationPolicy.allocated],
        flexible_received=received[AllocationPolicy.flexible],
        categories=categories,
        goals=_goal_results(session, plan, contributions),
        investments=_investment_results(session, plan, contributions, invested),
        reserve_planned=plan.reserve_paise,
        reserve_added=_added_by_close(session, plan.month) if is_closed else left_over,
        reserve_spent=sum(t.amount_paise for t in transactions if _is_paid_from_reserve(t)),
        unpaid=_unpaid_before(subscriptions, month_bounds(plan.month)[1]),
        accruals=accruals,
    )


def close_month(session: Session, plan: AllocationPlan, summary: MonthSummary) -> None:
    session.add_all(summary.accruals)
    if summary.reserve_added:
        last_day = month_bounds(plan.month)[1] - timedelta(days=1)
        session.add(
            ReserveEntry(entry_date=last_day, month=plan.month, amount_paise=summary.reserve_added)
        )
    plan.status = PlanStatus.closed


def is_category_spending(transaction: Transaction) -> bool:
    """An expense for this month only, not from the reserve or for a subscription."""
    return (
        transaction.direction == TxnDirection.outflow
        and transaction.reserve_entry is None
        and transaction.subscription_id is None
        and transaction.spread_months is None
    )


def _is_paid_from_reserve(transaction: Transaction) -> bool:
    return (
        transaction.direction == TxnDirection.outflow and transaction.reserve_entry is not None
    )


def _added_by_close(session: Session, month: str) -> int:
    query = select(ReserveEntry.amount_paise).where(ReserveEntry.month == month)
    return session.scalar(query) or 0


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
    """This month's share of every paid cycle. An unpaid cycle has not bought anything yet.

    A regular investment is not a cost, so it has none.
    """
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
        if subscription.investment_id is None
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


def _contributions(session: Session, month: str) -> list[GoalContribution]:
    """What went to goals from this month's income. Money from the reserve was income before."""
    query = select(GoalContribution).where(
        GoalContribution.month == month, GoalContribution.reserve_entry_id.is_(None)
    )
    return list(session.scalars(query))


def _invested(session: Session, transactions: list[Transaction]) -> Counter[int]:
    """What this month added to each investment, by account id. Not what the reserve paid for."""
    brokers = set(session.scalars(select(Account.id).where(Account.type == AccountType.broker)))
    changes = account_changes(t for t in transactions if t.reserve_entry is None)
    return Counter({account_id: changes[account_id] for account_id in brokers & changes.keys()})


def _goal_results(
    session: Session, plan: AllocationPlan, contributions: list[GoalContribution]
) -> list[SetAside]:
    planned = _planned(plan, PlanTargetType.goal)
    added: Counter[int] = Counter()
    for contribution in contributions:
        added[contribution.goal_id] += contribution.amount_paise
    return [
        SetAside(goal.name, planned.get(goal.id, 0), added[goal.id])
        for goal in session.scalars(select(Goal).order_by(Goal.name))
        if goal.id in planned or added[goal.id]
    ]


def _investment_results(
    session: Session,
    plan: AllocationPlan,
    contributions: list[GoalContribution],
    invested: Counter[int],
) -> list[SetAside]:
    """Money that also counted for a goal is shown there, so it is left out here."""
    planned = _planned(plan, PlanTargetType.investment)
    added = Counter(invested)
    for contribution in contributions:
        transfer = contribution.transaction
        if transfer:
            # Not the account of the goal, as that link may have changed since.
            is_bought = contribution.amount_paise > 0
            account_id = transfer.counter_account_id if is_bought else transfer.account_id
            added[account_id] -= contribution.amount_paise
    return [
        SetAside(account.name, planned.get(account.id, 0), added[account.id])
        for account in session.scalars(select(Account).order_by(Account.name))
        if account.id in planned or added[account.id]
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
