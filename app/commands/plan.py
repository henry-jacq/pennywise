"""`pennywise plan`: decide where each month's income goes."""

from pathlib import Path
from typing import Annotated

import typer
import yaml
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.commands.problems import print_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.schemas import AllocationPlanCreate
from app.services.planning import build_plan, load_plan_file, save_plan

plan_app = typer.Typer(no_args_is_help=True, help="Plan where each month's income goes.")

PlanPath = Annotated[
    Path, typer.Argument(exists=True, dir_okay=False, help="YAML plan to check.")
]


@plan_app.command("validate")
def plan_validate(file: PlanPath) -> None:
    """Check that a plan uses exactly the month's income."""
    with SessionLocal() as session:
        plan = _checked_plan(session, file)
    typer.echo(f"{plan.month}: all of {format_inr(plan.allocatable_income)} is allocated.")


@plan_app.command("save")
def plan_save(file: PlanPath) -> None:
    """Check a plan and store it for its month, replacing the earlier version."""
    with SessionLocal.begin() as session:
        plan = _checked_plan(session, file)
        try:
            save_plan(session, plan)
        except ValueError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(code=1)
    typer.echo(f"Saved the plan for {plan.month}.")


def _checked_plan(session: Session, file: Path) -> AllocationPlanCreate:
    try:
        return build_plan(session, load_plan_file(file))
    except (yaml.YAMLError, UnicodeDecodeError) as error:
        typer.echo(f"{file} is not valid YAML: {error}", err=True)
    except ValidationError as error:
        print_problems(error)
    except ValueError as error:
        typer.echo(str(error), err=True)
    raise typer.Exit(code=1)
