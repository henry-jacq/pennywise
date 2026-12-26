"""Command line interface for Pennywise."""

import tomllib
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError
from sqlalchemy import select

from db import SessionLocal, init_db
from models import Subscription, SubscriptionStatus
from money import format_inr
from seed import load_seed_file, seed

app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)
db_app = typer.Typer(no_args_is_help=True, help="Set up the database.")
subs_app = typer.Typer(no_args_is_help=True, help="Track subscriptions.")
app.add_typer(db_app, name="db")
app.add_typer(subs_app, name="subs")

SeedFile = Annotated[
    Path, typer.Argument(exists=True, dir_okay=False, help="TOML file to load.")
]


@db_app.command("init")
def db_init() -> None:
    """Create or upgrade the database tables."""
    init_db()
    typer.echo("Database is up to date.")


@db_app.command("seed")
def db_seed(file: SeedFile) -> None:
    """Add starting data. Existing rows are left alone."""
    try:
        data = load_seed_file(file)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        typer.echo(f"{file} is not valid TOML: {error}", err=True)
        raise typer.Exit(code=1)
    except ValidationError as error:
        for problem in error.errors():
            location = ".".join(str(part) for part in problem["loc"])
            typer.echo(f"{location or 'file'}: {problem['msg']}", err=True)
        raise typer.Exit(code=1)

    with SessionLocal.begin() as session:
        added = seed(session, data)
    typer.echo(f"Added {added} rows.")


@subs_app.command("list")
def subs_list() -> None:
    """Show each active subscription and what it costs per month."""
    active = (SubscriptionStatus.active, SubscriptionStatus.trial)
    query = (
        select(Subscription)
        .where(Subscription.status.in_(active))
        .order_by(Subscription.name)
    )
    with SessionLocal() as session:
        monthly_costs = {
            sub.name: sub.monthly_accrual_paise() for sub in session.scalars(query)
        }

    for name, paise in monthly_costs.items():
        typer.echo(f"{name:<30} {format_inr(paise):>14}")
    typer.echo(f"{'Total per month':<30} {format_inr(sum(monthly_costs.values())):>14}")


if __name__ == "__main__":
    app()
