"""`pennywise subs`: track subscriptions."""

from calendar import month_abbr
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Annotated

import typer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cli.problems import show_problems
from app.commands.subs_change import change_app
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import CycleStatus, Subscription
from app.reports.text import alert_report
from app.services.alerts import payment_alerts
from app.services.billing import cash_by_month, cost_by_month, planned_until
from app.services.subscriptions import RUNNING, synced_subscriptions

subs_app = typer.Typer(
    no_args_is_help=True, help="Track subscriptions and regular investments (SIPs)."
)
subs_app.add_typer(change_app)  # no name, so its commands appear directly under subs

Year = Annotated[int, typer.Argument(min=2000, max=2100, help="Year to show.")]

# On the 1 to 5 scale, a subscription used this little is worth questioning.
LOW_USE = 2
# A month is a cash spike when it takes at least this many times the average month.
SPIKE_FACTOR = 2


@subs_app.command("list")
def subs_list() -> None:
    """Show what each active subscription costs per month, and what you invest each month."""
    with SessionLocal() as session:
        running = _active_subscriptions(session)
        costs = _monthly_amounts(sub for sub in running if sub.investment is None)
        invested = _monthly_amounts(sub for sub in running if sub.investment)

    _print_monthly(costs)
    if invested:
        typer.echo("\nInvested each month")
        _print_monthly(invested)


@subs_app.command("upcoming")
@show_problems()
def subs_upcoming(
    days: Annotated[int, typer.Option(min=0, help="How many days ahead to look.")] = 60,
) -> None:
    """Show payments that are due soon or overdue."""
    today = date.today()
    last_day = today + timedelta(days=days)
    with SessionLocal() as session:
        due = sorted(
            (cycle.due_date, subscription.name, cycle.expected_amount_paise)
            for subscription in synced_subscriptions(session, today)
            for cycle in subscription.cycles
            if cycle.status == CycleStatus.upcoming and cycle.due_date <= last_day
        )

    for due_date, name, paise in due:
        note = "  overdue" if due_date < today else ""
        typer.echo(f"{due_date}  {name:<30} {format_inr(paise):>14}{note}")
    total = sum(paise for _, _, paise in due)
    typer.echo(f"{'Total':<42} {format_inr(total):>14}")


@subs_app.command("calendar")
@show_problems()
def subs_calendar(year: Year) -> None:
    """Show the cash needed each month, also for SIPs, and flag expensive months."""
    today = date.today()
    with SessionLocal() as session:
        cash = cash_by_month(synced_subscriptions(session, today), year)
    total = sum(cash)
    notes = [
        "  cash spike" if paise and paise * 12 >= total * SPIKE_FACTOR else ""
        for paise in cash
    ]
    _print_year(year, cash, notes, today)


@subs_app.command("accrual")
@show_problems()
def subs_accrual(year: Year) -> None:
    """Show the cost of each month, with payments spread over what they cover. No SIPs."""
    today = date.today()
    with SessionLocal() as session:
        cost = cost_by_month(synced_subscriptions(session, today), year)
    _print_year(year, cost, [""] * 12, today)


@subs_app.command("review")
def subs_review() -> None:
    """Show what each subscription costs per year next to how much you use it. No SIPs."""
    with SessionLocal() as session:
        rows = [
            (sub.annual_cost_paise(), sub.name, sub.utilization)
            for sub in _active_subscriptions(session)
            if sub.investment is None
        ]
    for cost, name, use in sorted(rows, key=lambda row: row[0], reverse=True):
        typer.echo(f"{name:<30} {format_inr(cost):>14}  {_describe_use(use)}")
    typer.echo(f"{'Total per year':<30} {format_inr(sum(row[0] for row in rows)):>14}")


@subs_app.command("alerts")
@show_problems()
def subs_alerts() -> None:
    """Show payments that need attention now, worst consequence first."""
    today = date.today()
    with SessionLocal() as session:
        alerts = payment_alerts(synced_subscriptions(session, today), today)
        report = alert_report(alerts, today)
    typer.echo(report or "Nothing needs attention.")


def _active_subscriptions(session: Session) -> list[Subscription]:
    query = (
        select(Subscription)
        .where(Subscription.status.in_(RUNNING))
        .order_by(Subscription.name)
    )
    return list(session.scalars(query))


def _monthly_amounts(subscriptions: Iterable[Subscription]) -> dict[str, int]:
    return {sub.name: sub.monthly_accrual_paise() for sub in subscriptions}


def _print_monthly(amounts: dict[str, int]) -> None:
    for name, paise in amounts.items():
        typer.echo(f"{name:<30} {format_inr(paise):>14}")
    typer.echo(f"{'Total per month':<30} {format_inr(sum(amounts.values())):>14}")


def _describe_use(use: int | None) -> str:
    if use is None:
        return "use not rated"
    return f"use {use}/5" + ("  worth keeping?" if use <= LOW_USE else "")


def _print_year(year: int, amounts: list[int], notes: list[str], today: date) -> None:
    for month, (paise, note) in enumerate(zip(amounts, notes), start=1):
        typer.echo(f"{month_abbr[month]} {year} {format_inr(paise):>14}{note}")
    typer.echo(f"{'Total':<8} {format_inr(sum(amounts)):>14}")
    if date(year, 12, 31) >= planned_until(today):
        typer.echo(f"Incomplete: payments are only planned up to {planned_until(today)}.")
