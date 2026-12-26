"""What each report contains, and how it looks as text. email_html.py has the email version."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from app.core.money import format_inr
from app.models import LapseImpact
from app.services.alerts import Alert
from app.services.closing import MonthSummary

LAPSE_NOTES = {
    LapseImpact.data_loss: "you lose data",
    LapseImpact.penalty: "you pay a penalty",
    LapseImpact.service_stops: "the service stops",
    LapseImpact.none: "",
}


@dataclass
class Row:
    name: str
    amounts: list[int]
    is_overspent: bool = False


@dataclass
class Section:
    title: str
    columns: list[str]
    rows: list[Row]


def month_sections(summary: MonthSummary) -> list[Section]:
    """Sections without rows are left out."""
    income = _planned_row("Income", summary.income_planned, summary.income_received)
    spending = [
        _planned_row(c.name, c.planned, c.actual, is_overspent=c.actual > c.planned)
        for c in summary.categories
    ]
    goals = [_planned_row(goal.name, goal.planned, goal.added) for goal in summary.goals]
    envelopes = [
        Row(e.envelope.name, [e.added, e.spent, e.balance], is_overspent=e.balance < 0)
        for e in summary.envelopes
    ]
    sections = [
        Section("Budget", ["Planned", "Actual", "Left"], [income, *spending]),
        Section("Goals", ["Planned", "Added", "Left"], goals),
        Section("Envelopes", ["Added", "Spent", "Balance"], envelopes),
    ]
    return [section for section in sections if section.rows]


def month_notes(summary: MonthSummary) -> list[str]:
    notes = [f"Unpaid: {c.subscription.name}, due {long_date(c.due_date)}" for c in summary.unpaid]
    if summary.flexible_received:
        notes.insert(0, f"Flexible income to assign: {format_inr(summary.flexible_received)}")
    return notes


def month_report(summary: MonthSummary) -> str:
    blocks = [_section_text(section) for section in month_sections(summary)]
    blocks.append("\n".join(month_notes(summary)))
    return "\n\n".join(blocks).rstrip()


def alert_report(alerts: list[Alert], today: date) -> str:
    return "\n".join(_describe_alert(alert, today) for alert in alerts)


def long_date(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def _planned_row(name: str, planned: int, actual: int, is_overspent: bool = False) -> Row:
    return Row(name, [planned, actual, planned - actual], is_overspent)


def _section_text(section: Section) -> str:
    lines = [_columns(section.title, section.columns)]
    lines += [_columns(row.name, map(format_inr, row.amounts)) for row in section.rows]
    return "\n".join(lines)


def _describe_alert(alert: Alert, today: date) -> str:
    due = alert.cycle.due_date
    timing = f"overdue since {due}" if due < today else f"due {due}"
    consequence = LAPSE_NOTES[alert.subscription.lapse_impact]
    if consequence:
        timing += f", {consequence} after {alert.last_safe_day}"
    amount = format_inr(alert.cycle.expected_amount_paise)
    return f"{alert.subscription.name:<30} {amount:>14}  {timing}"


def _columns(name: str, values: Iterable[str]) -> str:
    return f"{name:<30}" + "".join(f"{value:>15}" for value in values)
