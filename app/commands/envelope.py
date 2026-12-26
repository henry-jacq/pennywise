"""`pennywise envelope`: see what each envelope holds."""

import typer
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import Envelope
from app.services.envelopes import spent_since_close

envelope_app = typer.Typer(no_args_is_help=True, help="See your envelopes.")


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
    typer.echo("Balances are updated when you close a month.")
