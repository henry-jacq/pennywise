"""`pennywise invest`: what your investments are worth."""

from datetime import date
from typing import Annotated

import typer

from app.cli.options import PastDate, parse_amount_or_zero
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import Account
from app.reports.text import describe_edit
from app.services.accounts import find_holding, holdings, record_value
from app.services.lookup import find_by_name

invest_app = typer.Typer(
    no_args_is_help=True, help="Track investments. Each one is an account of the type broker."
)


@invest_app.command("list")
def invest_list() -> None:
    """Show what each investment is worth, and the last edit of its value."""
    with SessionLocal() as session:
        found = [holding for holding in holdings(session) if holding.account.is_active]
        for holding in found:
            line = f"{holding.account.name:<20} {format_inr(holding.value):>14}"
            if holding.edits:
                line += f"  edited {describe_edit(holding.edits[-1])}"
            typer.echo(line)
    typer.echo(f"{'Total':<20} {format_inr(sum(holding.value for holding in found)):>14}")
    typer.echo('To invest more: pennywise tx add AMOUNT --to "NAME" --account "YOUR BANK"')


@invest_app.command("value")
@show_problems()
def invest_value(
    name: str,
    value: Annotated[
        int,
        typer.Argument(parser=parse_amount_or_zero, metavar="RUPEES", help="What it is worth."),
    ],
    note: Annotated[
        str, typer.Option(prompt="Why did it change?", help="Why the value changed.")
    ],
    on: PastDate = None,
) -> None:
    """Change what an investment is worth, and say why."""
    day = on.date() if on else date.today()
    with SessionLocal.begin() as session:
        record_value(session, find_by_name(session, Account, name), value, day, note)
    typer.echo(f"Saved: {name} was worth {format_inr(value)} on {day}.")


@invest_app.command("history")
@show_problems()
def invest_history(name: str) -> None:
    """Show every edit of an investment's value and why it was made, newest first."""
    with SessionLocal() as session:
        holding = find_holding(session, find_by_name(session, Account, name))
        for edit in reversed(holding.edits):
            typer.echo(f"{format_inr(edit.value):>14}  {describe_edit(edit)}")
    if not holding.edits:
        typer.echo(f'No edits yet. Add one with: pennywise invest value "{name}" RUPEES')
