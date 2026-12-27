"""`pennywise savings`: what you have set aside and what your investments are worth."""

from datetime import date

import typer

from app.core.db import SessionLocal
from app.reports.text import savings_text
from app.services.savings import savings_overview


def savings() -> None:
    """Show your savings and investments, apart from goals for buying something."""
    with SessionLocal() as session:
        typer.echo(savings_text(savings_overview(session, date.today())))
