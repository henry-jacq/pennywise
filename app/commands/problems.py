"""Shows validation errors to the user."""

import typer
from pydantic import ValidationError


def print_problems(error: ValidationError) -> None:
    for problem in error.errors():
        location = ".".join(str(part) for part in problem["loc"])
        message = f"{location}: {problem['msg']}" if location else problem["msg"]
        typer.echo(message, err=True)
