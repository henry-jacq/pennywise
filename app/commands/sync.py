"""`pennywise sync`: see shared versions and settle conflicts."""

from enum import Enum

import typer

from app.cli.autosync import shared_folder, sync_now
from app.cli.problems import show_problems
from app.core.money import format_inr
from app.services.sync import Version, compare, keep, latest, read_versions

sync_app = typer.Typer(no_args_is_help=True, help="Share data between your devices.")

MAX_DIFFERENCES = 10


@sync_app.command("status")
@show_problems()
def sync_status() -> None:
    """Show the latest version, or what differs when two devices disagree."""
    newest = latest(read_versions(shared_folder().folder))
    if not newest:
        typer.echo("Nothing has been shared yet.")
    for version in newest:
        saved_at = f"{version.saved_at.astimezone():%Y-%m-%d %H:%M}"
        typer.echo(f"{version.name}  saved {saved_at} on {version.device}")
        if len(newest) > 1:
            _print_differences(version, newest)
    if len(newest) > 1:
        typer.echo("Keep one with: pennywise sync keep NAME. Then add what the others had.")


@sync_app.command("keep")
@show_problems()
def sync_keep(name: str) -> None:
    """Settle a conflict by keeping one version on every device."""
    typer.confirm(f"Keep {name} and drop what only the others have?", abort=True)
    keep(shared_folder(), name)
    sync_now()
    typer.echo(f"{name} is now the latest version.")


def _print_differences(version: Version, newest: list[Version]) -> None:
    transactions, differences = compare(version, newest)
    for transaction in transactions:
        amount = format_inr(transaction.amount_paise)
        note = transaction.description or ""
        typer.echo(
            f"    only here: {transaction.txn_date}  {transaction.direction.value:<9}"
            f"{amount:>14}  {note}".rstrip()
        )
    for difference in differences[:MAX_DIFFERENCES]:
        values = ", ".join(_describe(name, value) for name, value in difference.values.items())
        typer.echo(f"    {difference.table}, {difference.row_name}: {values}")
    if len(differences) > MAX_DIFFERENCES:
        typer.echo(f"    and {len(differences) - MAX_DIFFERENCES} more differences")


def _describe(name: str, value: object) -> str:
    if name.endswith("_paise") and isinstance(value, int):
        return f"{name.removesuffix('_paise').replace('_', ' ')} {format_inr(value)}"
    shown = value.value if isinstance(value, Enum) else value
    return f"{name.replace('_', ' ')} {shown}"
