"""Keeps this device up to date: syncs before and after each command when SYNC_FOLDER is set."""

import socket
import sys
from datetime import datetime, timezone

import typer
from sqlalchemy.exc import ProgrammingError

from app.cli.problems import show_problems
from app.core.config import sync_folder, syncthing_settings
from app.core.db import SessionLocal
from app.core.syncthing import wait_for_files
from app.services.sync import Shared, sync


def sync_around(ctx: typer.Context) -> None:
    """Load the latest data before the command, and share what the command changed."""
    group = ctx.invoked_subcommand
    if sync_folder() is None or group == "sync" or "--help" in sys.argv:
        return
    _wait_for_syncthing()
    if group == "mail":
        _sync_for_mail()
        return
    if group != "db":  # db init must work before there is anything to sync
        sync_now()
    ctx.call_on_close(sync_now)


@show_problems()
def sync_now() -> None:
    try:
        with SessionLocal.begin() as session:
            loaded = sync(session, shared_folder())
    except ProgrammingError as error:
        raise ValueError("Sync needs new tables. Run: pennywise db init") from error
    if loaded:
        # Not on stdout, which may be piped into another command.
        typer.echo(f"Loaded newer data from {loaded.device}.", err=True)


def shared_folder() -> Shared:
    folder = sync_folder()
    if folder is None:
        raise ValueError("Set SYNC_FOLDER in .env to sync between devices")
    return Shared(folder, socket.gethostname(), datetime.now(timezone.utc))


def _wait_for_syncthing() -> None:
    settings, folder = syncthing_settings(), sync_folder()
    warning = wait_for_files(settings, folder) if settings and folder else None
    if warning:
        typer.echo(f"Note: {warning}", err=True)


def _sync_for_mail() -> None:
    """A reminder based on older data is better than none, so problems do not stop it."""
    try:
        sync_now()
    except typer.Exit:
        typer.echo("Not synced. This email uses the data on this device.", err=True)
