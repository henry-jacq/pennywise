"""Bar graphs made of text, for the terminal and plain emails."""

from app.core.money import format_inr
from app.models import Goal
from app.reports.text import goal_percent
from app.services.trends import MonthTotal

WIDTH = 30


def amount_graph(rows: list[tuple[str, int]]) -> str:
    """One bar for each name. The longest bar is the largest amount."""
    largest = max((amount for _, amount in rows), default=0)
    return "\n".join(
        f"{name:<20} {_bar(amount, largest)} {format_inr(amount):>14}" for name, amount in rows
    )


def month_graph(totals: list[MonthTotal]) -> str:
    rows = []
    for total in totals:
        rows += [(f"{total.month}  Received", total.received), ("         Spent", total.spent)]
    return amount_graph(rows)


def goal_graph(goals: list[Goal]) -> str:
    return "\n".join(
        f"{goal.name:<20} {_bar(goal_percent(goal), 100)} {goal_percent(goal):>4}%"
        for goal in goals
    )


def _bar(value: int, full: int) -> str:
    """Always the same width, so the numbers behind the bars line up."""
    if value <= 0 or full <= 0:
        return " " * WIDTH
    # At least one block, so a small amount does not look like nothing.
    length = min(max(value * WIDTH // full, 1), WIDTH)
    return ("█" * length).ljust(WIDTH)
