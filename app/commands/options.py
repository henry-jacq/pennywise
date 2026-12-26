"""Options shared by more than one command."""

import re
from datetime import date, datetime
from typing import Annotated

import typer

from app.core.money import to_paise
from app.models.base import MONTH_REGEX


def parse_amount(text: str) -> int:
    try:
        paise = to_paise(text)
    except ValueError as error:
        raise typer.BadParameter(str(error))
    if paise <= 0:
        raise typer.BadParameter("amount must be more than zero")
    return paise


def reject_future(day: datetime | None) -> datetime | None:
    if day and day.date() > date.today():
        raise typer.BadParameter("date is in the future")
    return day


def check_month(month: str | None) -> str | None:
    if month and not re.fullmatch(MONTH_REGEX, month):
        raise typer.BadParameter("write the month as YYYY-MM")
    return month


PaidAmount = Annotated[
    int, typer.Argument(parser=parse_amount, metavar="AMOUNT", help="Amount in rupees.")
]
Month = Annotated[str, typer.Argument(callback=check_month, help="Month, such as 2027-01.")]
PastDate = Annotated[
    datetime | None,
    typer.Option(
        "--on", formats=["%Y-%m-%d"], callback=reject_future, help="Date. Default: today."
    ),
]
