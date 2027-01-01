"""`pennywise tx`: record transactions."""

from datetime import date
from typing import Annotated

import typer
from sqlalchemy.orm import Session

from app.cli.options import PastDate, check_month
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.core.months import month_of
from app.models import (
    BillingCycle,
    CycleStatus,
    Transaction,
)
from app.schemas import TransactionCreate
from app.reports.text import describe_transaction
from app.services.closing import require_open_months
from app.services.reserve import pay_from_reserve, reserve_balance
from app.services.savings import record_transfer
from app.services.subscriptions import synced_subscriptions
from app.services.transactions import (
    build_transaction,
    delete_transaction,
    likely_payments,
    settle_cycle,
    transactions_in,
)

tx_app = typer.Typer(no_args_is_help=True, help="Record money in, out and between accounts.")

Text = str | None


@tx_app.command("add")
@show_problems()
def tx_add(
    amount: Annotated[str, typer.Argument(help="Amount in rupees.")],
    category: Annotated[Text, typer.Option(help="Money spent on a category.")] = None,
    income: Annotated[Text, typer.Option(help="Money received from an income source.")] = None,
    to: Annotated[Text, typer.Option(help="Money moved to another account.")] = None,
    account: Annotated[
        Text, typer.Option(help="Account used. Optional if you have only one.")
    ] = None,
    on: PastDate = None,
    note: Annotated[Text, typer.Option(help="A short description.")] = None,
    months: Annotated[
        int | None, typer.Option(help="Spread the cost over this many months, starting now.")
    ] = None,
    from_reserve: Annotated[
        bool, typer.Option("--from-reserve", help="Pay it from the reserve, not from this month.")
    ] = False,
    tag: Annotated[
        list[str] | None, typer.Option(help="A label, such as goa-trip. Can be given twice.")
    ] = None,
) -> None:
    """Record one transaction. Give one of --category, --income or --to."""
    entry = TransactionCreate(
        amount=amount,
        date=on.date() if on else date.today(),
        category=category,
        income=income,
        to_account=to,
        account=account,
        note=note,
        spread_months=months,
        tags=tag or [],
        from_reserve=from_reserve,
    )
    with SessionLocal.begin() as session:
        transaction = build_transaction(session, entry)
        require_open_months(session, transaction)
        if entry.from_reserve:
            pay_from_reserve(session, transaction)
        # A spread expense has its monthly cost already, and the reserve pays no subscriptions.
        may_be_subscription = not (entry.income or entry.spread_months or entry.from_reserve)
        cycle = _ask_for_payment(session, transaction) if may_be_subscription else None
        if cycle:
            settle_cycle(cycle, transaction)
            require_open_months(session, transaction)
        goals = [entry.goal.name for entry in record_transfer(session, transaction)]
        held = reserve_balance(session)
    typer.echo(f"Saved {format_inr(entry.amount)} on {entry.date}.")
    if entry.from_reserve:
        typer.echo(f"The reserve holds {format_inr(held)} now.")
    for goal in goals:
        typer.echo(f"This also counts for your goal {goal}.")


@tx_app.command("list")
def tx_list(
    month: Annotated[
        Text, typer.Argument(callback=check_month, help="Month. Default: this month.")
    ] = None,
) -> None:
    """Show a month's transactions with the number used to delete or tag them."""
    with SessionLocal() as session:
        for transaction in transactions_in(session, month or month_of(date.today())):
            typer.echo(describe_transaction(transaction))


@tx_app.command("delete")
@show_problems()
def tx_delete(number: Annotated[int, typer.Argument(help="Number shown by tx list.")]) -> None:
    """Delete one transaction. What it changed, such as a paid subscription, is undone too."""
    with SessionLocal.begin() as session:
        transaction = session.get(Transaction, number)
        if transaction is None:
            raise ValueError(f"no transaction {number}")
        require_open_months(session, transaction)

        typer.echo(describe_transaction(transaction))
        cycle = transaction.billing_cycle
        if cycle:
            typer.echo(f"{cycle.subscription.name}, due {cycle.due_date}, becomes unpaid again.")
        delete_transaction(session, transaction)
        # Nothing is saved until the session ends, so answering no undoes it.
        typer.confirm("Delete it?", abort=True)
    typer.echo("Deleted.")


def _ask_for_payment(session: Session, transaction: Transaction) -> BillingCycle | None:
    """Let the user say which subscription payment this is, if any."""
    subscriptions = synced_subscriptions(session, date.today())
    for cycle in likely_payments(subscriptions, transaction):
        if typer.confirm(_payment_question(cycle)):
            return cycle
    return None


def _payment_question(cycle: BillingCycle) -> str:
    name = cycle.subscription.name
    if cycle.status == CycleStatus.paid:
        return f"Is this the {name} payment you already marked as paid on {cycle.paid_on}?"
    expected = format_inr(cycle.expected_amount_paise)
    return f"Is this the {name} payment due {cycle.due_date} (expected {expected})?"
