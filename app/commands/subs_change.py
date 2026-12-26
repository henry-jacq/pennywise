"""The `pennywise subs` commands that change a subscription."""

from datetime import date, datetime
from typing import Annotated

import typer

from app.commands.options import PaidAmount, PastDate, parse_amount
from app.commands.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import CycleStatus, LapseImpact, Subscription
from app.services.billing import next_open_cycle
from app.services.closing import require_open_month
from app.services.lookup import find_by_name
from app.services.subscriptions import cancel, change_price, pause, resume, synced_subscription
from app.services.transactions import pay_cycle

change_app = typer.Typer()

Amount = Annotated[
    int | None,
    typer.Option(parser=parse_amount, metavar="RUPEES", help="Default: the expected price."),
]


@change_app.command("pay")
@show_problems()
def subs_pay(name: str, amount: Amount = None, on: PastDate = None) -> None:
    """Mark the oldest unpaid payment as paid and record the transaction."""
    today = date.today()
    paid_on = on.date() if on else today
    with SessionLocal.begin() as session:
        require_open_month(session, paid_on)
        subscription = synced_subscription(session, name, today)
        cycle = next_open_cycle(subscription)
        if cycle is None:
            raise ValueError(f"{name} has no unpaid payments")

        expected = cycle.expected_amount_paise
        paid = expected if amount is None else amount
        if paid != expected:
            typer.echo(f"Note: the expected price is {format_inr(expected)}.")
        typer.confirm(
            f"Mark {name}, due {cycle.due_date}, as paid: {format_inr(paid)} on {paid_on}?",
            abort=True,
        )
        pay_cycle(cycle, paid, paid_on)
        message = _next_payment(subscription)
    typer.echo(message)


@change_app.command("edit")
@show_problems()
def subs_edit(
    name: str,
    use: Annotated[
        int | None, typer.Option(min=1, max=5, help="How much you use it, 5 is most.")
    ] = None,
    lapse: Annotated[
        LapseImpact | None, typer.Option(help="What happens if you miss a payment.")
    ] = None,
    remind: Annotated[
        int | None, typer.Option(min=0, help="Days before the due date to alert you.")
    ] = None,
    grace: Annotated[
        int | None, typer.Option(min=0, help="Days it keeps working after the due date.")
    ] = None,
) -> None:
    """Set the details used by review and alerts."""
    with SessionLocal.begin() as session:
        subscription = find_by_name(session, Subscription, name)
        if use is not None:
            subscription.utilization = use
        if lapse is not None:
            subscription.lapse_impact = lapse
        if remind is not None:
            subscription.reminder_days_before = remind
        if grace is not None:
            subscription.grace_days = grace
    typer.echo("Saved.")


@change_app.command("price")
@show_problems()
def subs_price(
    name: str,
    amount: PaidAmount,
    start: Annotated[
        datetime | None,
        typer.Option("--from", formats=["%Y-%m-%d"], help="First day of the price. Default: today."),
    ] = None,
) -> None:
    """Change the price of payments due from a date."""
    today = date.today()
    with SessionLocal.begin() as session:
        subscription = synced_subscription(session, name, today)
        change_price(subscription, amount, start.date() if start else today, today)
        message = _next_payment(subscription)
    typer.echo(message)


@change_app.command("pause")
@show_problems()
def subs_pause(name: str) -> None:
    """Stop billing for now. Missed payments are skipped."""
    today = date.today()
    with SessionLocal.begin() as session:
        subscription = synced_subscription(session, name, today)
        overdue = _overdue_dates(subscription, today)
        pause(subscription, today)
        if overdue:
            typer.confirm(f"Skip the unpaid payments due {overdue} and pause?", abort=True)
    typer.echo(f"{name} is paused.")


@change_app.command("resume")
@show_problems()
def subs_resume(
    name: str,
    on: Annotated[
        datetime | None,
        typer.Option(
            formats=["%Y-%m-%d"], help="Next payment. Default: today, or when paid time runs out."
        ),
    ] = None,
) -> None:
    """Start billing again after a pause or cancellation."""
    today = date.today()
    with SessionLocal.begin() as session:
        subscription = synced_subscription(session, name, today)
        resume(subscription, on.date() if on else None, today)
        message = _next_payment(subscription)
    typer.echo(message)


@change_app.command("cancel")
@show_problems()
def subs_cancel(
    name: str,
    on: Annotated[
        datetime | None,
        typer.Option(formats=["%Y-%m-%d"], help="First day without it. Default: today."),
    ] = None,
    reason: Annotated[str | None, typer.Option(help="Why you cancelled.")] = None,
) -> None:
    """Stop billing for good. History is kept."""
    today = date.today()
    end = on.date() if on else today
    with SessionLocal.begin() as session:
        subscription = synced_subscription(session, name, today)
        cancel(subscription, end, reason, today)
        overdue = _overdue_dates(subscription, today)
        if overdue:
            typer.echo(f"Still unpaid: {overdue}. Use an earlier --on date if you do not owe it.")
        typer.confirm(f"Cancel {name} from {end}?", abort=True)
    typer.echo(f"{name} is cancelled.")


def _next_payment(subscription: Subscription) -> str:
    cycle = next_open_cycle(subscription)
    if cycle is None:
        return "Saved. No payment is planned."
    return f"Saved. Next payment: {format_inr(cycle.expected_amount_paise)} on {cycle.due_date}."


def _overdue_dates(subscription: Subscription, today: date) -> str:
    return ", ".join(
        str(cycle.due_date)
        for cycle in subscription.cycles
        if cycle.status == CycleStatus.upcoming and cycle.due_date < today
    )
