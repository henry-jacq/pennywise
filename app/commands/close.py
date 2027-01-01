"""`pennywise close`: finish a month."""

from datetime import date

import typer

from app.cli.options import Month
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.reports.text import month_report
from app.services.closing import close_month, plan_to_close, summarise_month
from app.services.reserve import reserve_balance
from app.services.subscriptions import synced_subscriptions


@show_problems()
def close(month: Month) -> None:
    """Compare a month with its plan, add what is left to the reserve and lock the month."""
    today = date.today()
    with SessionLocal.begin() as session:
        plan = plan_to_close(session, month, today)
        summary = summarise_month(session, plan, synced_subscriptions(session, today))
        typer.echo(month_report(summary))
        close_month(session, plan, summary)
        # Nothing is saved until the session ends, so answering no undoes it all.
        typer.confirm(f"Close {month}? This cannot be undone", abort=True)
        held = reserve_balance(session)
    typer.echo(f"{month} is closed. The reserve holds {format_inr(held)}.")
    typer.echo("See what to do with it: pennywise reserve show")
