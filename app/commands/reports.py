"""Reports as text, shared by the commands that print them and the ones that email them."""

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


def alert_report(alerts: list[Alert], today: date) -> str:
    return "\n".join(_describe_alert(alert, today) for alert in alerts)


def month_report(month: str, summary: MonthSummary) -> str:
    lines = [
        _row(month, "Planned", "Actual", "Left"),
        _amounts("Income", summary.income_planned, summary.income_received),
    ]
    lines += [_amounts(c.name, c.planned, c.actual) for c in summary.categories]
    lines.append("")

    if summary.goals:
        lines.append(_row("Goals", "Planned", "Added", "Left"))
        lines += [_amounts(goal.name, goal.planned, goal.added) for goal in summary.goals]
        lines.append("")

    if summary.envelopes:
        lines.append(_row("Envelopes", "Added", "Spent", "Balance"))
    for result in summary.envelopes:
        amounts = [format_inr(paise) for paise in (result.added, result.spent, result.balance)]
        lines.append(_row(result.envelope.name, *amounts))
    if summary.flexible_received:
        lines.append(f"Flexible income to assign: {format_inr(summary.flexible_received)}")
    lines += [f"Unpaid: {c.subscription.name}, due {c.due_date}" for c in summary.unpaid]
    return "\n".join(lines)


def _describe_alert(alert: Alert, today: date) -> str:
    due = alert.cycle.due_date
    timing = f"overdue since {due}" if due < today else f"due {due}"
    consequence = LAPSE_NOTES[alert.subscription.lapse_impact]
    if consequence:
        timing += f", {consequence} after {alert.last_safe_day}"
    amount = format_inr(alert.cycle.expected_amount_paise)
    return f"{alert.subscription.name:<30} {amount:>14}  {timing}"


def _amounts(name: str, planned: int, actual: int) -> str:
    return _row(name, format_inr(planned), format_inr(actual), format_inr(planned - actual))


def _row(name: str, *values: str) -> str:
    return f"{name:<30}" + "".join(f"{value:>15}" for value in values)
