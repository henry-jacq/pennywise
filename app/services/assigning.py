"""Give money that is left over from closed months to a goal or an envelope."""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.money import format_inr
from app.models import AllocationPlan, Assignment, Envelope, Goal, PlanStatus
from app.services.goals import contribute


def money_to_assign(session: Session) -> int:
    """Left over and flexible income of all closed months, less what is already assigned."""
    left_over = select(
        func.sum(
            func.coalesce(AllocationPlan.left_over_paise, 0) + AllocationPlan.flexible_income_paise
        )
    ).where(AllocationPlan.status == PlanStatus.closed)
    assigned = select(func.sum(Assignment.amount_paise))
    return int(session.scalar(left_over) or 0) - int(session.scalar(assigned) or 0)


def assign(session: Session, amount_paise: int, target: Goal | Envelope, today: date) -> Assignment:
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
        assignment.contribution = contribute(target, amount_paise, today)
    else:
        assignment.envelope = target
        target.current_balance_paise += amount_paise
    session.add(assignment)
    return assignment


def undo_assignment(session: Session, assignment: Assignment) -> None:
    """Take the money back. A later close has already counted it, so then it must stay."""
    if assignment.after_month != _newest_closed_month(session):
        raise ValueError("a month was closed since, so this can no longer be undone")
    if assignment.goal:
        _require_held(assignment.goal.name, assignment.goal.current_amount_paise, assignment)
        assignment.goal.current_amount_paise -= assignment.amount_paise
        session.delete(assignment.contribution)
    else:
        _require_held(
            assignment.envelope.name, assignment.envelope.current_balance_paise, assignment
        )
        assignment.envelope.current_balance_paise -= assignment.amount_paise
    session.delete(assignment)


def _require_held(name: str, held: int, assignment: Assignment) -> None:
    if held < assignment.amount_paise:
        raise ValueError(f"{name} no longer holds that much")


def _newest_closed_month(session: Session) -> str | None:
    closed = select(func.max(AllocationPlan.month)).where(
        AllocationPlan.status == PlanStatus.closed
    )
    return session.scalar(closed)
