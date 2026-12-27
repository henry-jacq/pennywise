"""`pennywise db`: set up the database."""

import tomllib
from datetime import date
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy.exc import ProgrammingError

from app.cli.problems import show_problems
from app.core.db import SessionLocal, init_db
from app.services.seed import load_seed_file, seed
from app.services.transfer import export_data, import_data, read_file, write_file

db_app = typer.Typer(no_args_is_help=True, help="Set up the database.")

SeedFile = Annotated[
    Path, typer.Argument(exists=True, dir_okay=False, help="TOML file to load.")
]


@db_app.command("init")
def db_init() -> None:
    """Create or upgrade the database tables."""
    try:
        init_db()
    except ProgrammingError as error:  # otherwise the advice would be to run this command
        raise RuntimeError("the update failed, and the reason is above") from error
    typer.echo("Database is up to date.")


@db_app.command("seed")
@show_problems()
def db_seed(file: SeedFile) -> None:
    """Add starting data. Existing rows are left alone."""
    try:
        data = load_seed_file(file)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        typer.echo(f"{file} is not valid TOML: {error}", err=True)
        raise typer.Exit(code=1)

    with SessionLocal.begin() as session:
        added = seed(session, data)
    typer.echo(f"Added {added} rows.")


@db_app.command("export")
@show_problems()
def db_export(
    file: Annotated[
        Path | None,
        typer.Argument(help="File to create. Default: pennywise-DATE.json in your home folder."),
    ] = None,
) -> None:
    """Save all data to a file, as a backup or to move it. Tables are not included."""
    file = file or Path.home() / f"pennywise-{date.today()}.json"
    with SessionLocal() as session:
        # Every table is read as it was at one moment, even if something else is writing.
        session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        data = export_data(session)
    try:
        write_file(file, data)
    except OSError as error:
        raise ValueError(f"cannot write {file}: {error.strerror}") from error
    typer.echo(f"Saved to {file}. It holds your real figures, so keep it private.")


@db_app.command("import")
@show_problems()
def db_import(
    file: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="File made by db export.")
    ],
) -> None:
    """Load an exported file into an empty database. Run db init first."""
    data = read_file(file)
    with SessionLocal.begin() as session:
        added = import_data(session, data)
    typer.echo(f"Added {added} rows.")
