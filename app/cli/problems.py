"""Shows errors to the user as short messages instead of tracebacks."""

from collections.abc import Iterator
from contextlib import contextmanager

import typer
from pydantic import ValidationError
from sqlalchemy.exc import ProgrammingError
from typer.core import TyperGroup

from app.core.db import OUT_OF_DATE, needs_update


@contextmanager
def show_problems() -> Iterator[None]:
    """Use as a decorator on a command: `@show_problems()`."""
    try:
        yield
    except ValidationError as error:
        for problem in error.errors():
            location = ".".join(str(part) for part in problem["loc"])
            message = f"{location}: {problem['msg']}" if location else problem["msg"]
            typer.echo(message, err=True)
        raise typer.Exit(code=1)
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=1)


class PennywiseGroup(TyperGroup):
    """All commands together. Says what to do when the tables do not fit this version."""

    def invoke(self, ctx: typer.Context) -> object:
        try:
            return super().invoke(ctx)
        except ProgrammingError:
            if not needs_update():
                raise
        typer.echo(OUT_OF_DATE, err=True)
        raise typer.Exit(code=1)
