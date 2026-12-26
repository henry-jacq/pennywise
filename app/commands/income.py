"""`pennywise income`: see and change what you expect to earn."""

from typing import Annotated

import typer
from sqlalchemy import select

from app.cli.options import parse_amount
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import IncomeSource
from app.services.lookup import find_by_name

income_app = typer.Typer(no_args_is_help=True, help="See and change your income sources.")


@income_app.command("list")
def income_list() -> None:
    """Show each income source and whether it counts in monthly plans."""
    with SessionLocal() as session:
        for source in session.scalars(select(IncomeSource).order_by(IncomeSource.name)):
            details = f"{source.cadence.value}, {source.allocation_policy.value}"
            if not source.is_active:
                details += ", inactive"
            amount = format_inr(source.expected_amount_paise)
            typer.echo(f"{source.name:<30} {amount:>14}  {details}")


@income_app.command("edit")
@show_problems()
def income_edit(
    name: str,
    amount: Annotated[
        int | None,
        typer.Option(parser=parse_amount, metavar="RUPEES", help="The new expected amount."),
    ] = None,
    active: Annotated[
        bool | None,
        typer.Option("--active/--inactive", help="Inactive income is left out of plans."),
    ] = None,
) -> None:
    """Change the expected amount, or stop and restart a source."""
    if amount is None and active is None:
        raise ValueError("give --amount, --active or --inactive")
    with SessionLocal.begin() as session:
        source = find_by_name(session, IncomeSource, name)
        if amount is not None:
            source.expected_amount_paise = amount
        if active is not None:
            source.is_active = active
    typer.echo("Saved. Plans already saved keep the old income until you save them again.")
