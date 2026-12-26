"""`pennywise dashboard`: where things stand, on one screen."""

from datetime import date
from typing import Annotated

import typer

from app.cli.options import check_month
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.months import month_of
from app.reports.text import dashboard_text, month_email_text
from app.services.closing import finished_plan, summarise_month
from app.services.insights import build_dashboard, month_insights
from app.services.subscriptions import synced_subscriptions


@show_problems()
def dashboard(
    month: Annotated[
        str | None,
        typer.Argument(callback=check_month, help="A finished month. Default: today."),
    ] = None,
) -> None:
    """Show this month so far, payments due and goal progress, or a finished month's summary."""
    today = date.today()
    with SessionLocal() as session:
        subscriptions = synced_subscriptions(session, today)
        if month in (None, month_of(today)):
            typer.echo(dashboard_text(build_dashboard(session, subscriptions, today), today))
            return
        plan = finished_plan(session, month, today)
        summary = summarise_month(session, plan, subscriptions)
        insights = month_insights(session, plan, summary, subscriptions, today)
        typer.echo(month_email_text(summary, insights))
