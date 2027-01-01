"""How far each goal is, and what the reserve, emergency fund and investments hold together.

An investment goal can be linked to a broker account. It then holds what the account is worth, and
money moved to or from the account counts for the goal, so nothing is recorded twice.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.months import month_of
from app.models import (
    Account,
    AccountType,
    Goal,
    GoalContribution,
    GoalKind,
    Transaction,
    TxnDirection,
)
from app.services.accounts import Holding, account_changes, find_holding, holdings
from app.services.goals import GoalProgress, forecast
from app.services.reserve import reserve_balance


@dataclass
class Asset:
    """An investment. Without an account its value is what was added to its goal by hand."""

    name: str
    value: int
    holding: Holding | None
    progress: GoalProgress | None


@dataclass
class Savings:
    """`set_aside` are the emergency funds."""

    reserve: int
    set_aside: list[GoalProgress]
    assets: list[Asset]

    @property
    def total(self) -> int:
        funds = sum(progress.saved for progress in self.set_aside)
        return self.reserve + funds + sum(asset.value for asset in self.assets)

    @property
    def unfinished_fund(self) -> GoalProgress | None:
        """The emergency fund to fill first, before trying new investments."""
        return next((p for p in self.set_aside if not p.is_reached), None)


def goal_progress(session: Session, day: date) -> list[GoalProgress]:
    """Every active goal as it was at the end of a day, most important first."""
    values = {holding.account.id: holding.value for holding in holdings(session, day)}
    later = _added_after(session, day)
    query = select(Goal).where(Goal.is_active).order_by(Goal.priority, Goal.name)
    return [
        forecast(goal, values[goal.account_id], day)
        if goal.account_id
        else forecast(goal, goal.current_amount_paise - later.get(goal.id, 0), day)
        for goal in session.scalars(query)
    ]


def purchase_goals(progress: list[GoalProgress]) -> list[GoalProgress]:
    return [p for p in progress if p.goal.kind == GoalKind.purchase]


def savings_overview(session: Session, day: date) -> Savings:
    """Everything that is not meant for buying something. An earlier day shows how it was then."""
    progress = goal_progress(session, day)
    linked = {p.goal.account_id: p for p in progress if p.goal.account_id}
    assets = [
        Asset(h.account.name, h.value, h, linked.get(h.account.id))
        for h in holdings(session, day)
        if h.account.is_active or h.account.id in linked
    ]
    assets += [
        Asset(p.goal.name, p.saved, None, p)
        for p in progress
        if p.goal.kind == GoalKind.investment and not p.goal.account_id
    ]
    set_aside = [p for p in progress if p.goal.kind == GoalKind.emergency_fund]
    return Savings(reserve_balance(session, day), set_aside, assets)


def link_goal(session: Session, goal: Goal, account: Account) -> None:
    """From now on the goal holds what the account is worth. Earlier entries stay as they are."""
    if goal.kind != GoalKind.investment:
        raise ValueError(f"{goal.name} is not an investment goal, so it cannot follow an account")
    if account.type != AccountType.broker:
        raise ValueError(f"{account.name} is not an investment. Choose an account of type broker")
    query = select(Goal).where(Goal.account_id == account.id, Goal.id != goal.id)
    other = session.scalars(query).one_or_none()
    if other:
        raise ValueError(
            f"{account.name} is already linked to {other.name}. "
            f'Unlink it first: pennywise goal edit "{other.name}" --unlink'
        )
    goal.account = account


def unlink_goal(session: Session, goal: Goal) -> None:
    """The goal keeps what the account is worth now, and is changed by hand from here on."""
    if goal.account is None:
        raise ValueError(f"{goal.name} is not linked to an account")
    goal.current_amount_paise = find_holding(session, goal.account).value
    goal.account = None


def record_transfer(session: Session, transfer: Transaction) -> list[GoalContribution]:
    """Save a transaction. Money moved to or from a linked account also counts for its goal."""
    session.add(transfer)
    if transfer.direction != TxnDirection.transfer:
        return []
    moved = account_changes([transfer])
    contributions = [
        GoalContribution(
            goal=goal,
            transaction=transfer,
            month=month_of(transfer.txn_date),
            amount_paise=moved[goal.account_id],
        )
        for goal in session.scalars(select(Goal).where(Goal.account_id.in_(moved)))
    ]
    session.add_all(contributions)
    return contributions


def _added_after(session: Session, day: date) -> dict[int, int]:
    """What was added to each goal in later months. Contributions have a month, not a day."""
    query = (
        select(GoalContribution.goal_id, func.sum(GoalContribution.amount_paise))
        .where(GoalContribution.month > month_of(day))
        .group_by(GoalContribution.goal_id)
    )
    return {goal_id: int(amount) for goal_id, amount in session.execute(query)}
