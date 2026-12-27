"""`pennywise assign`: give the money left over from closed months a purpose."""

from datetime import date
from typing import Annotated

import typer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cli.options import parse_amount
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import Account, Assignment, Envelope, Goal
from app.services.assigning import assign, money_to_assign, undo_assignment
from app.services.lookup import find_by_name


@show_problems()
def assign_money(
    amount: Annotated[
        int | None,
        typer.Argument(parser=parse_amount, metavar="AMOUNT", help="Amount in rupees."),
    ] = None,
    goal: Annotated[str | None, typer.Option(help="The goal that gets it.")] = None,
    envelope: Annotated[str | None, typer.Option(help="The envelope that gets it.")] = None,
    account: Annotated[
        str | None,
        typer.Option(help="Where the money comes from, for a goal linked to an account."),
    ] = None,
    undo: Annotated[int | None, typer.Option(help="Number of an assignment to undo.")] = None,
) -> None:
    """Give left over money to a goal or envelope. Without options, show what is left."""
    if undo is not None and any((amount, goal, envelope, account)):
        raise ValueError("--undo is used on its own")
    if undo is None and amount is None and (goal or envelope or account):
        raise ValueError("give the amount too, such as: pennywise assign 500 --goal NAME")
    if amount is not None and bool(goal) == bool(envelope):
        raise ValueError("give one of --goal or --envelope")

    with SessionLocal.begin() as session:
        if undo is not None:
            _undo(session, undo)
        elif amount is not None:
            model, name = (Goal, goal) if goal else (Envelope, envelope)
            source = find_by_name(session, Account, account) if account else None
            assign(session, amount, find_by_name(session, model, name), date.today(), source)
            typer.echo(f"{name} got {format_inr(amount)}.")
        else:
            _show_assignments(session)
        session.flush()
        typer.echo(f"Left to assign: {format_inr(money_to_assign(session))}")


def _undo(session: Session, number: int) -> None:
    assignment = session.get(Assignment, number)
    if assignment is None:
        raise ValueError(f"no assignment {number}")
    undo_assignment(session, assignment)
    typer.echo("Undone.")


def _show_assignments(session: Session) -> None:
    for assignment in session.scalars(select(Assignment).order_by(Assignment.id)):
        target = assignment.goal or assignment.envelope
        amount = format_inr(assignment.amount_paise)
        typer.echo(f"{assignment.id:>5}  {assignment.assigned_on}  {amount:>14}  {target.name}")
