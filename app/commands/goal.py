"""`pennywise goal`: track savings goals."""

from datetime import date, datetime
from typing import Annotated

import typer
from sqlalchemy.orm import Session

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
from app.models import Account, Goal, GoalKind
from app.reports.text import goal_eta
from app.services.closing import require_open_month
from app.services.editing import change
from app.services.goals import GoalProgress, above_target, change_target, contribute
from app.services.lookup import find_by_name
from app.services.savings import goal_progress, link_goal, purchase_goals, unlink_goal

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
    """Show each thing you save up for, and when it is reached at your actual pace."""
    with SessionLocal() as session:
        goals = purchase_goals(goal_progress(session, date.today()))
        for progress in goals:
            _print_goal(progress)
    if not goals:
        typer.echo("You are not saving up for anything to buy.")
    typer.echo("Savings and investments have their own list: pennywise savings")


@goal_app.command("edit")
@show_problems()
def goal_edit(
    name: str,
    new_name: NewName = None,
    target: Annotated[
        int | None, typer.Option(parser=parse_amount, metavar="RUPEES", help="Amount to reach.")
    ] = None,
    note: Annotated[
        str | None, typer.Option(help="Why the target of an emergency fund is lower.")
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
    account: Annotated[
        str | None,
        typer.Option(help="Link an investment goal to the broker account it is kept in."),
    ] = None,
    unlink: Annotated[
        bool, typer.Option("--unlink", help="Take the link off. The goal keeps its value.")
    ] = False,
) -> None:
    """Change a goal. What an emergency fund holds above a lower target goes to the reserve."""
    if account and unlink:
        raise ValueError("give one of --account or --unlink")
    details = {
        "name": new_name,
        "monthly_contribution_paise": monthly,
        "target_date": by.date() if by else None,
        "priority": priority,
        "is_active": active,
    }
    is_changed = bool(account or unlink or target)
    with SessionLocal.begin() as session:
        if account or unlink:
            _change_link(session, find_by_name(session, Goal, name), account)
        if target:
            _change_target(session, find_by_name(session, Goal, name), target, note)
        if not is_changed or any(value is not None for value in details.values()):
            change(session, Goal, name, **details)
    typer.echo("Saved.")


def _change_target(session: Session, goal: Goal, target: int, note: str | None) -> None:
    extra = above_target(goal, target)
    if extra:
        typer.echo(f"{format_inr(extra)} is more than the new target, so it goes to the reserve.")
        note = note or typer.prompt("Why is the target lower?")
    change_target(session, goal, target, date.today(), note)


def _change_link(session: Session, goal: Goal, account: str | None) -> None:
    if account:
        link_goal(session, goal, find_by_name(session, Account, account))
    else:
        unlink_goal(session, goal)


def _change_goal(name: str, amount_paise: int, day: date) -> None:
    with SessionLocal.begin() as session:
        require_open_month(session, day)
        goal = find_by_name(session, Goal, name)
        contribute(goal, amount_paise, day)
        saved, target = goal.current_amount_paise, goal.target_amount_paise
        is_used_up = goal.kind == GoalKind.purchase and amount_paise < 0 and not saved
    typer.echo(f"{name}: {format_inr(saved)} of {format_inr(target)}.")
    if is_used_up:
        typer.echo("If you have bought it, take it off your list:")
        typer.echo(f'  pennywise goal edit "{name}" --inactive')


def _print_goal(progress: GoalProgress) -> None:
    saved, target = format_inr(progress.saved), format_inr(progress.goal.target_amount_paise)
    typer.echo(f"{progress.goal.name}: {saved} of {target} ({progress.percent}%)")

    source = "planned" if progress.is_planned_pace else "actual"
    monthly = format_inr(progress.monthly_paise)
    typer.echo(f"  {monthly} a month ({source}), {goal_eta(progress)}")
