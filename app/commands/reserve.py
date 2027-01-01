"""`pennywise reserve`: the savings that closed months build up."""

from datetime import date
from typing import Annotated

import typer

from app.cli.options import PaidAmount, PastDate, parse_amount_or_zero
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import Account, Goal, ReserveEntry
from app.reports.text import reserve_advice, reserve_history_text
from app.services.giving import give, take_back
from app.services.lookup import find_by_name
from app.services.reserve import correct_reserve, reserve_balance, reserve_history
from app.services.savings import savings_overview

reserve_app = typer.Typer(
    no_args_is_help=True, help="Your savings. Every closed month adds what is left over."
)

HOW_IT_GROWS = "Every month you close adds what is left over: pennywise close MONTH"


@reserve_app.command("show")
def reserve_show() -> None:
    """Show what the reserve holds, and what to do with it."""
    with SessionLocal() as session:
        savings = savings_overview(session, date.today())
        advice = reserve_advice(savings)
    if advice:
        typer.echo(f"{advice.text}\n  {advice.command}")
    elif savings.reserve < 0:
        short = format_inr(-savings.reserve)
        typer.echo(f"The reserve is {short} below zero: you used more than you received.")
        typer.echo(HOW_IT_GROWS)
    else:
        typer.echo(f"The reserve holds {format_inr(savings.reserve)}.\n{HOW_IT_GROWS}")
    typer.echo("\nHow it was built: pennywise reserve history")


@reserve_app.command("history")
def reserve_show_history() -> None:
    """Show everything that went in and out, with what the reserve held after it."""
    with SessionLocal() as session:
        steps = reserve_history(session)
        history = reserve_history_text(steps)
    typer.echo(history if steps else f"Nothing yet. {HOW_IT_GROWS}")


@reserve_app.command("give")
@show_problems()
def reserve_give(
    amount: PaidAmount,
    goal: Annotated[str | None, typer.Option(help="The goal that gets it.")] = None,
    invest: Annotated[str | None, typer.Option(help="The investment that gets it.")] = None,
    account: Annotated[
        str | None, typer.Option(help="The account the money leaves, when it is invested.")
    ] = None,
    note: Annotated[str | None, typer.Option(help="Why, for the history.")] = None,
) -> None:
    """Give money from the reserve to a goal or an investment."""
    if bool(goal) == bool(invest):
        raise ValueError("give one of --goal or --invest")
    with SessionLocal.begin() as session:
        target = (
            find_by_name(session, Goal, goal) if goal else find_by_name(session, Account, invest)
        )
        source = find_by_name(session, Account, account) if account else None
        give(session, amount, target, date.today(), source, note)
        held = reserve_balance(session)
    typer.echo(f"{goal or invest} got {format_inr(amount)}. The reserve holds {format_inr(held)}.")


@reserve_app.command("undo")
@show_problems()
def reserve_undo(
    number: Annotated[int, typer.Argument(help="Number shown by reserve history.")],
) -> None:
    """Take back money you gave to a goal or an investment."""
    with SessionLocal.begin() as session:
        entry = session.get(ReserveEntry, number)
        if entry is None:
            raise ValueError(f"no entry {number}. See: pennywise reserve history")
        take_back(session, entry)
        session.flush()
        held = reserve_balance(session)
    typer.echo(f"Undone. The reserve holds {format_inr(held)}.")


@reserve_app.command("set")
@show_problems()
def reserve_set(
    amount: Annotated[
        int,
        typer.Argument(parser=parse_amount_or_zero, metavar="RUPEES", help="What it really holds."),
    ],
    note: Annotated[
        str, typer.Option(prompt="Why did it change?", help="Why the amount is different.")
    ],
    on: PastDate = None,
) -> None:
    """Correct what the reserve holds, and say why."""
    with SessionLocal.begin() as session:
        correct_reserve(session, amount, on.date() if on else date.today(), note)
    typer.echo(f"Saved: the reserve holds {format_inr(amount)}.")
