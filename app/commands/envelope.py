"""`pennywise envelope`: see and change your envelopes."""

from typing import Annotated

import typer
from sqlalchemy import select

from app.cli.options import Active, NewName, parse_amount_or_zero
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import Envelope
from app.services.editing import change
from app.services.envelopes import spent_since_close

envelope_app = typer.Typer(no_args_is_help=True, help="See and change your envelopes.")


@envelope_app.command("list")
def envelope_list() -> None:
    """Show each envelope's balance and what was spent since it was last updated."""
    query = select(Envelope).where(Envelope.is_active).order_by(Envelope.name)
    typer.echo(f"{'Envelope':<30} {'Balance':>14} {'Spent since':>14} {'Target':>14}")
    with SessionLocal() as session:
        spent = spent_since_close(session)
        for envelope in session.scalars(query):
            balance = format_inr(envelope.current_balance_paise)
            target = envelope.target_balance_paise
            target_text = "none" if target is None else format_inr(target)
            typer.echo(
                f"{envelope.name:<30} {balance:>14} {format_inr(spent[envelope.id]):>14}"
                f" {target_text:>14}"
            )
    typer.echo("Balances are updated when you close a month or assign money.")


@envelope_app.command("edit")
@show_problems()
def envelope_edit(
    name: str,
    new_name: NewName = None,
    monthly: Annotated[
        int | None,
        typer.Option(parser=parse_amount_or_zero, metavar="RUPEES", help="Planned each month."),
    ] = None,
    target: Annotated[
        int | None,
        typer.Option(parser=parse_amount_or_zero, metavar="RUPEES", help="Balance to build up."),
    ] = None,
    allow_negative: Annotated[
        bool | None,
        typer.Option("--allow-negative/--no-negative", help="May spend more than it holds."),
    ] = None,
    active: Active = None,
) -> None:
    """Change an envelope. Its balance stays the same."""
    with SessionLocal.begin() as session:
        envelope = change(
            session,
            Envelope,
            name,
            name=new_name,
            monthly_contribution_paise=monthly,
            target_balance_paise=target,
            allow_negative=allow_negative,
            is_active=active,
        )
        if active is False and envelope.current_balance_paise:
            typer.echo(f"Note: it still holds {format_inr(envelope.current_balance_paise)}.")
    typer.echo("Saved.")
