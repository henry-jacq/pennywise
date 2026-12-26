"""`pennywise subs`: track subscriptions."""

from calendar import month_abbr
from datetime import date, datetime, timedelta
from typing import Annotated

import typer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.billing import (
    cash_by_month,
    cost_by_month,
    mark_paid,
    next_open_cycle,
    planned_until,
    sync_cycles,
)
from app.core.db import SessionLocal
from app.models import CycleStatus, Subscription, SubscriptionStatus
from app.core.money import format_inr, to_paise

subs_app = typer.Typer(no_args_is_help=True, help="Track subscriptions.")

Year = Annotated[int, typer.Argument(min=2000, max=2100, help="Year to show.")]


def parse_amount(text: str) -> int:
    try:
        paise = to_paise(text)
    except ValueError as error:
        raise typer.BadParameter(str(error))
    if paise <= 0:
        raise typer.BadParameter("amount must be more than zero")
    return paise


def reject_future(day: datetime | None) -> datetime | None:
    if day and day.date() > date.today():
        raise typer.BadParameter("payment date is in the future")
    return day


Amount = Annotated[
    int | None,
    typer.Option(parser=parse_amount, metavar="RUPEES", help="Default: the expected price."),
]
PaidOn = Annotated[
    datetime | None,
    typer.Option(
        "--on", formats=["%Y-%m-%d"], callback=reject_future, help="Payment date. Default: today."
    ),
]

# A month is a cash spike when it takes at least this many times the average month.
SPIKE_FACTOR = 2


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


@subs_app.command("pay")
def subs_pay(name: str, amount: Amount = None, on: PaidOn = None) -> None:
    """Mark the oldest unpaid payment of a subscription as paid."""
    today = date.today()
    paid_on = on.date() if on else today
    with SessionLocal.begin() as session:
        subscriptions = {sub.name: sub for sub in _synced_subscriptions(session, today)}
        if name not in subscriptions:
            typer.echo(f"No subscription called {name!r}. Known: {', '.join(subscriptions)}", err=True)
            raise typer.Exit(code=1)
        cycle = next_open_cycle(subscriptions[name])
        if cycle is None:
            typer.echo(f"{name} has no unpaid payments.", err=True)
            raise typer.Exit(code=1)

        expected = cycle.expected_amount_paise
        paid = expected if amount is None else amount
        if paid != expected:
            typer.echo(f"Note: the expected price is {format_inr(expected)}.")
        typer.confirm(
            f"Mark {name}, due {cycle.due_date}, as paid: {format_inr(paid)} on {paid_on}?",
            abort=True,
        )
        mark_paid(cycle, paid, paid_on)
        following = next_open_cycle(subscriptions[name])
        next_due = following.due_date if following else "none planned"
    typer.echo(f"Saved. Next payment: {next_due}.")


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
