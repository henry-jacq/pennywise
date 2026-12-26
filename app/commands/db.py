"""`pennywise db`: set up the database."""

import tomllib
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from app.commands.problems import print_problems
from app.core.db import SessionLocal, init_db
from app.services.seed import load_seed_file, seed

db_app = typer.Typer(no_args_is_help=True, help="Set up the database.")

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
        print_problems(error)
        raise typer.Exit(code=1)

    with SessionLocal.begin() as session:
        added = seed(session, data)
    typer.echo(f"Added {added} rows.")
