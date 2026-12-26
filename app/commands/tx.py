"""`pennywise tx`: record transactions."""

from datetime import date
from typing import Annotated

import typer
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.commands.options import PastDate
from app.commands.problems import print_problems
from app.commands.subs import synced_subscriptions
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import BillingCycle, CycleStatus, Transaction
from app.schemas import TransactionCreate
from app.services.transactions import build_transaction, likely_payments, settle_cycle

tx_app = typer.Typer(no_args_is_help=True, help="Record money in, out and between accounts.")

Text = str | None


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
