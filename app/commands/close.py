"""`pennywise close`: finish a month."""

from datetime import date

import typer

from app.commands.options import Month
from app.commands.subs import synced_subscriptions
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.services.closing import MonthSummary, close_month, plan_to_close, summarise_month


def close(month: Month) -> None:
    """Compare a month with its plan, then update envelopes and lock the month."""
    today = date.today()
    try:
        with SessionLocal.begin() as session:
            plan = plan_to_close(session, month, today)
            summary = summarise_month(session, plan, synced_subscriptions(session, today))
            _print_summary(month, summary)
            close_month(session, plan, summary)
            # Nothing is saved until the session ends, so answering no undoes it all.
            typer.confirm(f"Close {month}? This cannot be undone", abort=True)
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=1)
    typer.echo(f"{month} is closed.")


def _print_summary(month: str, summary: MonthSummary) -> None:
    _print_row(month, "Planned", "Actual", "Left")
    _print_amounts("Income", summary.income_planned, summary.income_received)
    for category in summary.categories:
        _print_amounts(category.name, category.planned, category.actual)
    typer.echo()

    if summary.envelopes:
        _print_row("Envelopes", "Added", "Spent", "Balance")
    for result in summary.envelopes:
        _print_row(
            result.envelope.name,
            format_inr(result.added),
            format_inr(result.spent),
            format_inr(result.balance),
        )
    for goal in summary.goals:
        typer.echo(f"Goal {goal.name}: {format_inr(goal.planned)} planned, not tracked yet")
    if summary.flexible_received:
        typer.echo(f"Flexible income to assign: {format_inr(summary.flexible_received)}")
    for cycle in summary.unpaid:
        typer.echo(f"Unpaid: {cycle.subscription.name}, due {cycle.due_date}")


def _print_amounts(name: str, planned: int, actual: int) -> None:
    _print_row(name, format_inr(planned), format_inr(actual), format_inr(planned - actual))


def _print_row(name: str, *values: str) -> None:
    typer.echo(f"{name:<30}" + "".join(f"{value:>15}" for value in values))
