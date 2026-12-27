"""`pennywise goal`: track savings goals."""

from datetime import date, datetime
from typing import Annotated

import typer
from sqlalchemy import select

from app.cli.options import (
    Active,
    NewName,
    PaidAmount,
    PastDate,
    parse_amount,
    parse_amount_or_zero,
)
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import Goal
from app.reports.text import goal_eta, goal_percent
from app.services.closing import require_open_month
from app.services.editing import change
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


@goal_app.command("edit")
@show_problems()
def goal_edit(
    name: str,
    new_name: NewName = None,
    target: Annotated[
        int | None, typer.Option(parser=parse_amount, metavar="RUPEES", help="Amount to reach.")
    ] = None,
    monthly: Annotated[
        int | None,
        typer.Option(parser=parse_amount_or_zero, metavar="RUPEES", help="Planned each month."),
    ] = None,
    by: Annotated[
        datetime | None, typer.Option(formats=["%Y-%m-%d"], help="When you want to reach it.")
    ] = None,
    priority: Annotated[int | None, typer.Option(help="Lower numbers are shown first.")] = None,
    active: Active = None,
) -> None:
    """Change a goal. The money saved in it stays the same."""
    with SessionLocal.begin() as session:
        change(
            session,
            Goal,
            name,
            name=new_name,
            target_amount_paise=target,
            monthly_contribution_paise=monthly,
            target_date=by.date() if by else None,
            priority=priority,
            is_active=active,
        )
    typer.echo("Saved.")


def _change_goal(name: str, amount_paise: int, day: date) -> None:
    with SessionLocal.begin() as session:
        require_open_month(session, day)
        goal = find_by_name(session, Goal, name)
        contribute(goal, amount_paise, day)
        saved, target = goal.current_amount_paise, goal.target_amount_paise
    typer.echo(f"{name}: {format_inr(saved)} of {format_inr(target)}.")


def _print_goal(goal: Goal, result: GoalForecast) -> None:
    saved, target = format_inr(goal.current_amount_paise), format_inr(goal.target_amount_paise)
    typer.echo(f"{goal.name}: {saved} of {target} ({goal_percent(goal)}%)")

    source = "planned" if result.is_planned_pace else "actual"
    typer.echo(f"  {format_inr(result.monthly_paise)} a month ({source}), {goal_eta(goal, result)}")
