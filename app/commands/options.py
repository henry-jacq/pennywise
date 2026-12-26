"""Options shared by more than one command."""

from datetime import date, datetime
from typing import Annotated

import typer


def reject_future(day: datetime | None) -> datetime | None:
    if day and day.date() > date.today():
        raise typer.BadParameter("date is in the future")
    return day


PastDate = Annotated[
    datetime | None,
    typer.Option(
        "--on", formats=["%Y-%m-%d"], callback=reject_future, help="Date. Default: today."
    ),
]
