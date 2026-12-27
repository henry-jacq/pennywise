"""`pennywise tag`: label transactions and see what each label adds up to."""

from typing import Annotated

import typer
from sqlalchemy.orm import Session

from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.models import Transaction
from app.reports.text import describe_transaction
from app.schemas import TagList
from app.services.tags import add_tags, remove_tags, tag_totals, tagged_transactions

tag_app = typer.Typer(no_args_is_help=True, help="Label transactions, such as goa-trip.")

Number = Annotated[int, typer.Argument(help="Number shown by tx list.")]
Tags = Annotated[list[str], typer.Argument(help="One or more tags, each a single word.")]


@tag_app.command("list")
def tag_list() -> None:
    """Show every tag, how often it is used and what was spent."""
    with SessionLocal() as session:
        totals = tag_totals(session)
    for total in totals:
        typer.echo(f"{total.name:<30} {format_inr(total.spent):>14}  used {total.count}x")
    if not totals:
        typer.echo("No tags yet. Add one with: pennywise tag add NUMBER TAG")


@tag_app.command("show")
@show_problems()
def tag_show(tag: str) -> None:
    """Show all transactions with a tag."""
    [name] = TagList(tags=[tag]).tags
    with SessionLocal() as session:
        found = tagged_transactions(session, name)
        for transaction in found:
            typer.echo(describe_transaction(transaction))
    if not found:
        raise ValueError(f"nothing has the tag {name}")


@tag_app.command("add")
@show_problems()
def tag_add(number: Number, tags: Tags) -> None:
    """Add tags to a transaction. Works in closed months too, as no amount changes."""
    names = TagList(tags=tags).tags
    with SessionLocal.begin() as session:
        transaction = _find(session, number)
        add_tags(transaction, names)
        typer.echo(describe_transaction(transaction))


@tag_app.command("remove")
@show_problems()
def tag_remove(number: Number, tags: Tags) -> None:
    """Take tags off a transaction."""
    names = TagList(tags=tags).tags
    with SessionLocal.begin() as session:
        transaction = _find(session, number)
        remove_tags(transaction, names)
        typer.echo(describe_transaction(transaction))


def _find(session: Session, number: int) -> Transaction:
    transaction = session.get(Transaction, number)
    if transaction is None:
        raise ValueError(f"no transaction {number}")
    return transaction
