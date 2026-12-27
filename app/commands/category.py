"""`pennywise category`: see and change your spending categories."""

from typing import Annotated

import typer
from sqlalchemy import select

from app.cli.options import Active, NewName
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.models import CategoryKind, ExpenseCategory
from app.services.editing import change

category_app = typer.Typer(no_args_is_help=True, help="See and change spending categories.")


@category_app.command("list")
def category_list() -> None:
    """Show each category and its kind."""
    with SessionLocal() as session:
        for category in session.scalars(select(ExpenseCategory).order_by(ExpenseCategory.name)):
            note = "" if category.is_active else ", inactive"
            typer.echo(f"{category.name:<30} {category.kind.value}{note}")


@category_app.command("edit")
@show_problems()
def category_edit(
    name: str,
    new_name: NewName = None,
    kind: Annotated[CategoryKind | None, typer.Option(help="What sort of spending it is.")] = None,
    active: Active = None,
) -> None:
    """Rename a category, change its kind, or leave it out of new plans."""
    with SessionLocal.begin() as session:
        change(session, ExpenseCategory, name, name=new_name, kind=kind, is_active=active)
    typer.echo("Saved. Use the new name in your plan file." if new_name else "Saved.")
