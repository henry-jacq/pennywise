"""Give money that is left over from closed months to a goal or an envelope."""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.money import format_inr
from app.models import (
    Account,
    AllocationPlan,
    Assignment,
    Envelope,
    Goal,
    GoalContribution,
    PlanStatus,
    Transaction,
    TxnDirection,
)
from app.services.goals import contribute, remove_contribution
from app.services.savings import record_transfer


NO_SOURCE = "--account is only for a goal that is linked to an account"


def money_to_assign(session: Session) -> int:
    """Left over and flexible income of all closed months, less what is already assigned."""
    left_over = select(
        func.sum(
            func.coalesce(AllocationPlan.left_over_paise, 0) + AllocationPlan.flexible_income_paise
        )
    ).where(AllocationPlan.status == PlanStatus.closed)
    assigned = select(func.sum(Assignment.amount_paise))
    return int(session.scalar(left_over) or 0) - int(session.scalar(assigned) or 0)


def assign(
    session: Session,
    amount_paise: int,
    target: Goal | Envelope,
    today: date,
    source: Account | None = None,
) -> Assignment:
    """`source` is the account the money leaves. Only a goal linked to an account needs one."""
    available = money_to_assign(session)
    if available <= 0:
        raise ValueError("there is nothing to assign. Closing a month adds what is left over")
    if amount_paise > available:
        raise ValueError(f"only {format_inr(available)} is left to assign")

    assignment = Assignment(
        assigned_on=today, after_month=_newest_closed_month(session), amount_paise=amount_paise
    )
    if isinstance(target, Goal):
        assignment.goal = target
        assignment.contribution = _give_to_goal(session, amount_paise, target, today, source)
    elif source:
        raise ValueError(NO_SOURCE)
    else:
        assignment.envelope = target
        target.current_balance_paise += amount_paise
    session.add(assignment)
    return assignment


def undo_assignment(session: Session, assignment: Assignment) -> None:
    """Take the money back. A later close has already counted it, so then it must stay."""
    if assignment.after_month != _newest_closed_month(session):
        raise ValueError("a month was closed since, so this can no longer be undone")
    if assignment.contribution:
        _take_from_goal(session, assignment.contribution)
    else:
        envelope = assignment.envelope
        if envelope.current_balance_paise < assignment.amount_paise:
            raise ValueError(f"{envelope.name} no longer holds that much")
        envelope.current_balance_paise -= assignment.amount_paise
    session.delete(assignment)


def _give_to_goal(
    session: Session, amount_paise: int, goal: Goal, today: date, source: Account | None
) -> GoalContribution:
    """For a goal kept in an account the money really moves there, so the transfer is recorded."""
    if goal.account is None:
        if source:
            raise ValueError(NO_SOURCE)
        return contribute(goal, amount_paise, today)
    if source is None:
        raise ValueError(
            f"{goal.name} is kept in {goal.account.name}, so the money has to move there. "
            'Say where it comes from with --account "YOUR BANK"'
        )
    if source is goal.account:
        raise ValueError("a transfer needs two different accounts")
    transfer = Transaction(
        txn_date=today,
        account_id=source.id,
        counter_account_id=goal.account.id,
        direction=TxnDirection.transfer,
        amount_paise=amount_paise,
        description="Left over money",
    )
    return next(c for c in record_transfer(session, transfer) if c.goal is goal)


def _take_from_goal(session: Session, contribution: GoalContribution) -> None:
    transfer = contribution.transaction
    if transfer is None:
        remove_contribution(session, contribution)
        return
    # Moving money between two linked accounts counted for both goals.
    both = select(GoalContribution).where(GoalContribution.transaction_id == transfer.id)
    for entry in session.scalars(both):
        remove_contribution(session, entry)
    session.delete(transfer)


def _newest_closed_month(session: Session) -> str | None:
    closed = select(func.max(AllocationPlan.month)).where(
        AllocationPlan.status == PlanStatus.closed
    )
    return session.scalar(closed)
