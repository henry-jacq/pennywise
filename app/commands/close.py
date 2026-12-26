"""`pennywise close`: finish a month."""

from datetime import date

import typer

from app.commands.options import Month
from app.commands.problems import show_problems
from app.commands.reports import month_report
from app.core.db import SessionLocal
from app.services.closing import close_month, plan_to_close, summarise_month
from app.services.subscriptions import synced_subscriptions


@show_problems()
def close(month: Month) -> None:
    """Compare a month with its plan, then update envelopes and lock the month."""
    today = date.today()
    with SessionLocal.begin() as session:
        plan = plan_to_close(session, month, today)
        summary = summarise_month(session, plan, synced_subscriptions(session, today))
        typer.echo(month_report(month, summary))
        close_month(session, plan, summary)
        # Nothing is saved until the session ends, so answering no undoes it all.
        typer.confirm(f"Close {month}? This cannot be undone", abort=True)
    typer.echo(f"{month} is closed.")
