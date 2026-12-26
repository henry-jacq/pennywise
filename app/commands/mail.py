"""`pennywise mail`: send reports by email."""

from datetime import date, timedelta
from typing import Annotated

import typer

from app.cli.options import check_month
from app.cli.problems import show_problems
from app.core.config import mail_settings
from app.core.db import SessionLocal
from app.core.mail import build_message, send_message
from app.core.months import month_of
from app.reports.email_html import alert_html, month_html, text_html
from app.reports.text import alert_report, month_email_text
from app.services.alerts import payment_alerts
from app.services.closing import finished_plan, summarise_month
from app.services.insights import month_insights
from app.services.subscriptions import synced_subscriptions

mail_app = typer.Typer(no_args_is_help=True, help="Email reports to the addresses in MAIL_TO.")


@mail_app.command("alerts")
@show_problems()
def mail_alerts() -> None:
    """Email the payments that need attention now. Sends nothing when there are none."""
    today = date.today()
    with SessionLocal() as session:
        alerts = payment_alerts(synced_subscriptions(session, today), today)
        text, html = alert_report(alerts, today), alert_html(alerts, today)
    if not alerts:
        typer.echo("Nothing needs attention, so no email was sent.")
        return
    _send(f"payments that need attention: {len(alerts)}", text, html)


@mail_app.command("summary")
@show_problems()
def mail_summary(
    month: Annotated[
        str | None, typer.Argument(callback=check_month, help="Month. Default: last month.")
    ] = None,
) -> None:
    """Email a finished month next to its plan. A closed month shows its final numbers."""
    today = date.today()
    month = month or month_of(today.replace(day=1) - timedelta(days=1))
    with SessionLocal() as session:
        plan = finished_plan(session, month, today)
        subscriptions = synced_subscriptions(session, today)
        summary = summarise_month(session, plan, subscriptions)
        insights = month_insights(session, plan, summary, subscriptions, today)
        text, html = month_email_text(summary, insights), month_html(month, summary, insights)
    _send(f"summary of {month}", text, html)


@mail_app.command("send")
@show_problems()
def mail_send(subject: Annotated[str, typer.Argument(help="Subject of the email.")]) -> None:
    """Email any text piped in, such as: pennywise goal list | pennywise mail send Goals"""
    text = typer.get_text_stream("stdin").read()
    if not text.strip():
        raise ValueError("there is no text to send")
    _send(subject, text, text_html(subject, text))


def _send(subject: str, text: str, html: str) -> None:
    settings = mail_settings()
    send_message(settings, build_message(settings, f"Pennywise: {subject}", text, html))
    typer.echo(f"Sent to {settings.to}.")
