"""Command line interface for Pennywise."""

import tomllib
from calendar import month_abbr
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from billing import cash_by_month, cost_by_month, planned_until, sync_cycles
from db import SessionLocal, init_db
from models import CycleStatus, Subscription, SubscriptionStatus
from money import format_inr
from seed import load_seed_file, seed

app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)
db_app = typer.Typer(no_args_is_help=True, help="Set up the database.")
subs_app = typer.Typer(no_args_is_help=True, help="Track subscriptions.")
app.add_typer(db_app, name="db")
app.add_typer(subs_app, name="subs")

SeedFile = Annotated[
    Path, typer.Argument(exists=True, dir_okay=False, help="TOML file to load.")
]
Year = Annotated[int, typer.Argument(min=2000, max=2100, help="Year to show.")]

# A month is a cash spike when it takes at least this many times the average month.
SPIKE_FACTOR = 2


@db_app.command("init")
def db_init() -> None:
    """Create or upgrade the database tables."""
    init_db()
    typer.echo("Database is up to date.")


@db_app.command("seed")
def db_seed(file: SeedFile) -> None:
    """Add starting data. Existing rows are left alone."""
    try:
        data = load_seed_file(file)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        typer.echo(f"{file} is not valid TOML: {error}", err=True)
        raise typer.Exit(code=1)
    except ValidationError as error:
        for problem in error.errors():
            location = ".".join(str(part) for part in problem["loc"])
            typer.echo(f"{location or 'file'}: {problem['msg']}", err=True)
        raise typer.Exit(code=1)

    with SessionLocal.begin() as session:
        added = seed(session, data)
    typer.echo(f"Added {added} rows.")


@subs_app.command("list")
def subs_list() -> None:
    """Show each active subscription and what it costs per month."""
    active = (SubscriptionStatus.active, SubscriptionStatus.trial)
    query = (
        select(Subscription)
        .where(Subscription.status.in_(active))
        .order_by(Subscription.name)
    )
    with SessionLocal() as session:
        monthly_costs = {
            sub.name: sub.monthly_accrual_paise() for sub in session.scalars(query)
        }

    for name, paise in monthly_costs.items():
        typer.echo(f"{name:<30} {format_inr(paise):>14}")
    typer.echo(f"{'Total per month':<30} {format_inr(sum(monthly_costs.values())):>14}")


@subs_app.command("upcoming")
def subs_upcoming(
    days: Annotated[int, typer.Option(min=0, help="How many days ahead to look.")] = 60,
) -> None:
    """Show payments that are due soon or overdue."""
    today = date.today()
    last_day = today + timedelta(days=days)
    with SessionLocal.begin() as session:
        due = sorted(
            (cycle.due_date, subscription.name, cycle.expected_amount_paise)
            for subscription in _synced_subscriptions(session, today)
            for cycle in subscription.cycles
            if cycle.status == CycleStatus.upcoming and cycle.due_date <= last_day
        )

    for due_date, name, paise in due:
        note = "  overdue" if due_date < today else ""
        typer.echo(f"{due_date}  {name:<30} {format_inr(paise):>14}{note}")
    total = sum(paise for _, _, paise in due)
    typer.echo(f"{'Total':<42} {format_inr(total):>14}")


@subs_app.command("calendar")
def subs_calendar(year: Year) -> None:
    """Show the cash needed each month and flag expensive months."""
    today = date.today()
    with SessionLocal.begin() as session:
        cash = cash_by_month(_synced_subscriptions(session, today), year)
    total = sum(cash)
    notes = [
        "  cash spike" if paise and paise * 12 >= total * SPIKE_FACTOR else ""
        for paise in cash
    ]
    _print_year(year, cash, notes, today)


@subs_app.command("accrual")
def subs_accrual(year: Year) -> None:
    """Show the cost of each month, with payments spread over what they cover."""
    today = date.today()
    with SessionLocal.begin() as session:
        cost = cost_by_month(_synced_subscriptions(session, today), year)
    _print_year(year, cost, [""] * 12, today)


def _synced_subscriptions(session: Session, today: date) -> list[Subscription]:
    subscriptions = list(session.scalars(select(Subscription)))
    try:
        for subscription in subscriptions:
            sync_cycles(subscription, today)
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=1)
    return subscriptions


def _print_year(year: int, amounts: list[int], notes: list[str], today: date) -> None:
    for month, (paise, note) in enumerate(zip(amounts, notes), start=1):
        typer.echo(f"{month_abbr[month]} {year} {format_inr(paise):>14}{note}")
    typer.echo(f"{'Total':<8} {format_inr(sum(amounts)):>14}")
    if date(year, 12, 31) >= planned_until(today):
        typer.echo(f"Incomplete: payments are only planned up to {planned_until(today)}.")


if __name__ == "__main__":
    app()
