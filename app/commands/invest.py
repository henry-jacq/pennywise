"""`pennywise invest`: what your investments are worth."""

from datetime import date
from typing import Annotated

import typer

from app.cli.options import PastDate, parse_amount_or_zero
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import Account
from app.reports.text import describe_gain
from app.services.accounts import holdings, record_value
from app.services.lookup import find_by_name

invest_app = typer.Typer(
    no_args_is_help=True, help="Track investments. Each one is an account of the type broker."
)


@invest_app.command("list")
def invest_list() -> None:
    """Show what you put in, what it is worth now and what you gained."""
    with SessionLocal() as session:
        found = holdings(session)
        typer.echo(f"{'Investment':<20} {'Put in':>14} {'Worth':>14}  Gain")
        for holding in found:
            put_in, value = format_inr(holding.put_in), format_inr(holding.value)
            valued = f"valued {holding.valued_on}" if holding.valued_on else "no value recorded"
            typer.echo(
                f"{holding.account.name:<20} {put_in:>14} {value:>14}"
                f"  {describe_gain(holding.put_in, holding.value)}, {valued}"
            )
    put_in, value = sum(h.put_in for h in found), sum(h.value for h in found)
    typer.echo(
        f"{'Total':<20} {format_inr(put_in):>14} {format_inr(value):>14}"
        f"  {describe_gain(put_in, value)}"
    )
    typer.echo('To invest more: pennywise tx add AMOUNT --to "NAME" --account "YOUR BANK"')


@invest_app.command("value")
@show_problems()
def invest_value(
    name: str,
    value: Annotated[
        int,
        typer.Argument(parser=parse_amount_or_zero, metavar="RUPEES", help="What it is worth."),
    ],
    on: PastDate = None,
) -> None:
    """Record what an investment is worth, as shown by your broker."""
    day = on.date() if on else date.today()
    with SessionLocal.begin() as session:
        record_value(session, find_by_name(session, Account, name), value, day)
    typer.echo(f"Saved: {name} was worth {format_inr(value)} on {day}.")
