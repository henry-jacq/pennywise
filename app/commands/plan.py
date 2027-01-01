"""`pennywise plan`: decide where each month's income goes."""

from datetime import date
from pathlib import Path
from typing import Annotated

import typer
import yaml
from sqlalchemy.orm import Session

from app.cli.options import Month, check_month
from app.cli.problems import show_problems
from app.core.db import SessionLocal
from app.core.money import format_inr
from app.core.months import month_of
from app.schemas import AllocationPlanCreate
from app.services.planning import (
    build_plan,
    delete_plan,
    find_plan,
    line_name,
    load_plan_file,
    save_plan,
)

plan_app = typer.Typer(no_args_is_help=True, help="Plan where each month's income goes.")

PlanPath = Annotated[
    Path, typer.Argument(exists=True, dir_okay=False, help="YAML plan to check.")
]


@plan_app.command("validate")
@show_problems()
def plan_validate(file: PlanPath) -> None:
    """Check that a plan uses exactly the month's income."""
    with SessionLocal() as session:
        plan = _checked_plan(session, file)
    typer.echo(f"{plan.month}: all of {format_inr(plan.allocatable_income)} is allocated.")


@plan_app.command("save")
@show_problems()
def plan_save(file: PlanPath) -> None:
    """Check a plan and store it for its month, replacing the earlier version."""
    with SessionLocal.begin() as session:
        plan = _checked_plan(session, file)
        save_plan(session, plan)
    typer.echo(f"Saved the plan for {plan.month}.")


@plan_app.command("show")
@show_problems()
def plan_show(
    month: Annotated[
        str | None, typer.Argument(callback=check_month, help="Month. Default: this month.")
    ] = None,
) -> None:
    """Show the plan saved for a month."""
    month = month or month_of(date.today())
    with SessionLocal() as session:
        plan = find_plan(session, month)
        if plan is None:
            raise ValueError(f"{month} has no saved plan")
        typer.echo(f"{month} ({plan.status.value})")
        for line in plan.lines:
            name = f"{line_name(session, line)} ({line.target_type.value})"
            typer.echo(f"{name:<45} {format_inr(line.amount_paise):>14}")
        typer.echo(f"{'Reserve':<45} {format_inr(plan.reserve_paise):>14}")
        typer.echo(f"{'Total':<45} {format_inr(plan.allocated_paise):>14}")


@plan_app.command("delete")
@show_problems()
def plan_delete(month: Month) -> None:
    """Delete the plan saved for a month that is not closed. Transactions stay."""
    with SessionLocal.begin() as session:
        delete_plan(session, month)
        # Nothing is saved until the session ends, so answering no undoes it.
        typer.confirm(f"Delete the plan for {month}?", abort=True)
    typer.echo("Deleted.")


def _checked_plan(session: Session, file: Path) -> AllocationPlanCreate:
    try:
        plan_file = load_plan_file(file)
    except (yaml.YAMLError, UnicodeDecodeError) as error:
        typer.echo(f"{file} is not valid YAML: {error}", err=True)
        raise typer.Exit(code=1)
    return build_plan(session, plan_file)
