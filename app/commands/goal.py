"""`pennywise goal`: track savings goals."""

from datetime import date

import typer
from sqlalchemy import select

from app.commands.options import PaidAmount, PastDate
from app.commands.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import Goal
from app.services.closing import require_open_month
from app.services.goals import GoalForecast, contribute, forecast
from app.services.lookup import find_by_name

goal_app = typer.Typer(no_args_is_help=True, help="Track savings goals.")


@goal_app.command("add")
@show_problems()
def goal_add(name: str, amount: PaidAmount, on: PastDate = None) -> None:
    """Record money set aside for a goal."""
    _change_goal(name, amount, on.date() if on else date.today())


@goal_app.command("withdraw")
@show_problems()
def goal_withdraw(name: str, amount: PaidAmount, on: PastDate = None) -> None:
    """Record money taken out of a goal, or undo a wrong entry."""
    _change_goal(name, -amount, on.date() if on else date.today())


@goal_app.command("list")
def goal_list() -> None:
    """Show each goal and when it is reached at your actual pace."""
    today = date.today()
    query = select(Goal).where(Goal.is_active).order_by(Goal.priority, Goal.name)
    with SessionLocal() as session:
        for goal in session.scalars(query):
            _print_goal(goal, forecast(goal, today))


def _change_goal(name: str, amount_paise: int, day: date) -> None:
    with SessionLocal.begin() as session:
        require_open_month(session, day)
        goal = find_by_name(session, Goal, name)
        contribute(goal, amount_paise, day)
        saved, target = goal.current_amount_paise, goal.target_amount_paise
    typer.echo(f"{name}: {format_inr(saved)} of {format_inr(target)}.")


def _print_goal(goal: Goal, result: GoalForecast) -> None:
    percent = goal.current_amount_paise * 100 // goal.target_amount_paise
    saved, target = format_inr(goal.current_amount_paise), format_inr(goal.target_amount_paise)
    typer.echo(f"{goal.name}: {saved} of {target} ({percent}%)")

    source = "planned" if result.is_planned_pace else "actual"
    typer.echo(f"  {format_inr(result.monthly_paise)} a month ({source}), {_eta(goal, result)}")


def _eta(goal: Goal, result: GoalForecast) -> str:
    if goal.remaining_paise == 0:
        return "reached"
    if result.reached_by is None:
        return "not getting closer"
    eta = f"reached by {result.reached_by:%b %Y}"
    if goal.target_date and result.reached_by > goal.target_date:
        return f"{eta}, later than your target of {goal.target_date:%b %Y}"
    return eta
