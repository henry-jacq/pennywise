"""`pennywise account`: see and change your accounts."""

from typing import Annotated

import typer
from sqlalchemy import select

from app.cli.options import Active, NewName, parse_balance
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import Account
from app.services.accounts import account_values, correct_balance
from app.services.editing import change
from app.services.lookup import find_by_name

account_app = typer.Typer(no_args_is_help=True, help="See and change your accounts.")


@account_app.command("list")
def account_list() -> None:
    """Show what each account holds now, and what your investments are worth."""
    query = select(Account).where(Account.is_active).order_by(Account.type, Account.name)
    total = 0
    with SessionLocal() as session:
        held = account_values(session)
        for account in session.scalars(query):
            total += held[account.id]
            amount = format_inr(held[account.id])
            typer.echo(f"{account.name:<30} {amount:>14}  {account.type.value.replace('_', ' ')}")
    typer.echo(f"{'Total':<30} {format_inr(total):>14}")


@account_app.command("edit")
@show_problems()
def account_edit(
    name: str,
    new_name: NewName = None,
    balance: Annotated[
        int | None,
        typer.Option(
            parser=parse_balance,
            metavar="RUPEES",
            help="What it really holds today. Corrects the opening balance.",
        ),
    ] = None,
    active: Active = None,
) -> None:
    """Rename an account, correct its balance, or stop using it."""
    with SessionLocal.begin() as session:
        if balance is not None:
            correct_balance(session, find_by_name(session, Account, name), balance)
        if balance is None or new_name is not None or active is not None:
            change(session, Account, name, name=new_name, is_active=active)
    typer.echo("Saved.")
