"""`pennywise tx`: record transactions."""

from datetime import date
from typing import Annotated

import typer
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.commands.options import PastDate, check_month
from app.commands.problems import print_problems
from app.commands.subs import synced_subscriptions
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.core.months import month_of
from app.models import (
    BillingCycle,
    CycleStatus,
    ExpenseCategory,
    Transaction,
    TxnDirection,
)
from app.schemas import TransactionCreate
from app.services.closing import require_open_month
from app.services.transactions import (
    build_transaction,
    delete_transaction,
    likely_payments,
    settle_cycle,
    transactions_in,
)

tx_app = typer.Typer(no_args_is_help=True, help="Record money in, out and between accounts.")

Text = str | None
SIGNS = {TxnDirection.inflow: "+", TxnDirection.outflow: "-", TxnDirection.transfer: ""}


@tx_app.command("add")
def tx_add(
    amount: Annotated[str, typer.Argument(help="Amount in rupees.")],
    category: Annotated[Text, typer.Option(help="Money spent on a category.")] = None,
    envelope: Annotated[Text, typer.Option(help="Money spent from an envelope.")] = None,
    income: Annotated[Text, typer.Option(help="Money received from an income source.")] = None,
    to: Annotated[Text, typer.Option(help="Money moved to another account.")] = None,
    account: Annotated[
        Text, typer.Option(help="Account used. Optional if you have only one.")
    ] = None,
    on: PastDate = None,
    note: Annotated[Text, typer.Option(help="A short description.")] = None,
) -> None:
    """Record one transaction. Give one of --category, --envelope, --income or --to."""
    try:
        entry = TransactionCreate(
            amount=amount,
            date=on.date() if on else date.today(),
            category=category,
            envelope=envelope,
            income=income,
            to_account=to,
            account=account,
            note=note,
        )
        with SessionLocal.begin() as session:
            require_open_month(session, entry.date)
            transaction = build_transaction(session, entry)
            cycle = _ask_for_payment(session, transaction) if entry.category else None
            if cycle:
                settle_cycle(cycle, transaction)
            session.add(transaction)
    except ValidationError as error:
        print_problems(error)
        raise typer.Exit(code=1)
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=1)
    typer.echo(f"Saved {format_inr(entry.amount)} on {entry.date}.")


@tx_app.command("list")
def tx_list(
    month: Annotated[
        Text, typer.Argument(callback=check_month, help="Month. Default: this month.")
    ] = None,
) -> None:
    """Show a month's transactions with the number used to delete them."""
    with SessionLocal() as session:
        for transaction in transactions_in(session, month or month_of(date.today())):
            typer.echo(_describe(session, transaction))


@tx_app.command("delete")
def tx_delete(number: Annotated[int, typer.Argument(help="Number shown by tx list.")]) -> None:
    """Delete one transaction. A subscription payment becomes unpaid again."""
    with SessionLocal.begin() as session:
        transaction = session.get(Transaction, number)
        if transaction is None:
            typer.echo(f"No transaction {number}.", err=True)
            raise typer.Exit(code=1)
        try:
            require_open_month(session, transaction.txn_date)
        except ValueError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(code=1)

        typer.echo(_describe(session, transaction))
        cycle = transaction.billing_cycle
        if cycle:
            typer.echo(f"{cycle.subscription.name}, due {cycle.due_date}, becomes unpaid again.")
        typer.confirm("Delete it?", abort=True)
        delete_transaction(session, transaction)
    typer.echo("Deleted.")


def _describe(session: Session, transaction: Transaction) -> str:
    amount = SIGNS[transaction.direction] + format_inr(transaction.amount_paise)
    note = f"  {transaction.description}" if transaction.description else ""
    return (
        f"{transaction.id:>5}  {transaction.txn_date}  {amount:>15}"
        f"  {_target_name(session, transaction)}  [{transaction.account.name}]{note}"
    )


def _target_name(session: Session, transaction: Transaction) -> str:
    if transaction.income_source:
        return transaction.income_source.name
    if transaction.counter_account:
        return f"to {transaction.counter_account.name}"
    if transaction.envelope:
        return f"{transaction.envelope.name} (envelope)"
    if transaction.subscription:
        return transaction.subscription.name
    return session.get_one(ExpenseCategory, transaction.category_id).name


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
