"""`pennywise plan`: decide where each month's income goes."""

from pathlib import Path
from typing import Annotated

import typer
import yaml
from pydantic import ValidationError

from app.commands.problems import print_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.services.planning import build_plan, load_plan_file

plan_app = typer.Typer(no_args_is_help=True, help="Plan where each month's income goes.")

PlanPath = Annotated[
    Path, typer.Argument(exists=True, dir_okay=False, help="YAML plan to check.")
]


@plan_app.command("validate")
def plan_validate(file: PlanPath) -> None:
    """Check that a plan uses exactly the month's income."""
    try:
        plan_file = load_plan_file(file)
        with SessionLocal() as session:
            plan = build_plan(session, plan_file)
    except (yaml.YAMLError, UnicodeDecodeError) as error:
        typer.echo(f"{file} is not valid YAML: {error}", err=True)
        raise typer.Exit(code=1)
    except ValidationError as error:
        print_problems(error)
        raise typer.Exit(code=1)
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=1)
    typer.echo(f"{plan.month}: all of {format_inr(plan.allocatable_income)} is allocated.")
