"""Entry point for the `pennywise` command."""

import typer

from app.commands.db import db_app
from app.commands.plan import plan_app
from app.commands.subs import subs_app

cli = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)
cli.add_typer(db_app, name="db")
cli.add_typer(subs_app, name="subs")
cli.add_typer(plan_app, name="plan")


if __name__ == "__main__":
    cli()
