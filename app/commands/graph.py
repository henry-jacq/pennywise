"""`pennywise graph`: see your money as bars."""

from datetime import date
from typing import Annotated

import typer
from sqlalchemy import select

from app.cli.options import check_month
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.months import month_of
from app.models import Goal
from app.reports.graphs import amount_graph, goal_graph, month_graph
from app.services.subscriptions import synced_subscriptions
from app.services.trends import month_totals, spending_by_category

graph_app = typer.Typer(no_args_is_help=True, help="See your money as bars.")


@graph_app.command("months")
@show_problems()
def graph_months(
    last: Annotated[int, typer.Option(min=1, max=24, help="How many months to show.")] = 6,
) -> None:
    """Compare what you received and spent each month."""
    today = date.today()
    with SessionLocal() as session:
        totals = month_totals(session, synced_subscriptions(session, today), today, last)
    typer.echo(month_graph(totals))
    typer.echo("Spending from envelopes is not included.")


@graph_app.command("categories")
@show_problems()
def graph_categories(
    month: Annotated[
        str | None, typer.Argument(callback=check_month, help="Month. Default: this month.")
    ] = None,
) -> None:
    """Show where the money went in a month, most expensive first."""
    today = date.today()
    month = month or month_of(today)
    with SessionLocal() as session:
        rows = spending_by_category(session, synced_subscriptions(session, today), month)
    typer.echo(amount_graph(rows) or f"Nothing was spent in {month}.")


@graph_app.command("goals")
def graph_goals() -> None:
    """Show how far along each goal is."""
    query = select(Goal).where(Goal.is_active).order_by(Goal.priority, Goal.name)
    with SessionLocal() as session:
        typer.echo(goal_graph(list(session.scalars(query))) or "No goals yet.")
