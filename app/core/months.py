"""Months written as YYYY-MM."""

from datetime import date


def month_of(day: date) -> str:
    return f"{day:%Y-%m}"


def month_bounds(month: str) -> tuple[date, date]:
    """The first day of the month and the first day of the next one."""
    first = date.fromisoformat(f"{month}-01")
    if first.month == 12:
        return first, date(first.year + 1, 1, 1)
    return first, date(first.year, first.month + 1, 1)
