"""What each report contains, and how it looks as text. email_html.py has the email version."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from app.core.money import format_inr
from app.core.months import month_bounds
from app.models import Goal, LapseImpact
from app.services.alerts import Alert
from app.services.closing import MonthSummary
from app.services.goals import GoalForecast
from app.services.insights import MonthInsights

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


@dataclass
class Block:
    """A title with one line per item: a name and what there is to say about it."""

    title: str
    lines: list[tuple[str, str]]


@dataclass
class Step:
    text: str
    command: str


@dataclass
class NextSteps:
    intro: str
    steps: list[Step]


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


def headline(insights: MonthInsights) -> str:
    spent, planned = format_inr(insights.spent), format_inr(insights.planned)
    left = insights.planned - insights.spent
    if left < 0:
        over = format_inr(-left)
        return f"You spent {spent}, which is {over} more than the {planned} you planned."
    return f"You spent {spent} of the {planned} you planned, so {format_inr(left)} is left."


def insight_blocks(insights: MonthInsights) -> list[Block]:
    """Blocks without lines are left out."""
    blocks = [
        Block(
            f"Compared with {month_name(insights.previous_month)}",
            [(change.name, _describe_change(change.difference)) for change in insights.changes],
        ),
        Block(
            "Goal progress",
            [
                (goal.name, f"{goal_percent(goal)}%, {goal_eta(goal, result)}")
                for goal, result in insights.goals
            ],
        ),
        Block(
            "Large payments ahead",
            [
                (
                    cycle.subscription.name,
                    f"{format_inr(cycle.expected_amount_paise)} on {long_date(cycle.due_date)}",
                )
                for cycle in insights.large_payments
            ],
        ),
    ]
    return [block for block in blocks if block.lines]


def next_steps(insights: MonthInsights) -> NextSteps:
    month = month_name(insights.month)
    if insights.is_closed:
        return NextSteps(f"{month} is closed. There is nothing left to do.", [])
    steps = [
        Step(
            "Check the entries. Is every payment and all income recorded?",
            f"pennywise tx list {insights.month}",
        )
    ]
    if insights.unpaid_count:
        unpaid = _count(insights.unpaid_count, "payment is", "payments are")
        steps.append(
            Step(
                f"{unpaid} still unpaid. Record each one you have paid.",
                'pennywise subs pay "NAME"',
            )
        )
    for result in insights.short_envelopes:
        steps.append(
            Step(
                f"The {result.envelope.name} envelope is {format_inr(-result.balance)} short. "
                "Give it more money in your plan file, then save the plan.",
                "pennywise plan save FILE",
            )
        )
    steps.append(
        Step(
            "Does everything look right? Close the month. This is final, so do it last.",
            f"pennywise close {insights.month}",
        )
    )
    return NextSteps(f"Before you close {month}:", steps)


def month_email_text(summary: MonthSummary, insights: MonthInsights) -> str:
    blocks = [headline(insights), month_report(summary)]
    for block in insight_blocks(insights):
        lines = [f"{name:<30}{details}" for name, details in block.lines]
        blocks.append("\n".join([block.title, *lines]))
    blocks.append(_steps_text(next_steps(insights)))
    return "\n\n".join(blocks)


def alert_report(alerts: list[Alert], today: date) -> str:
    if not alerts:
        return ""
    lines = [_describe_alert(alert, today) for alert in alerts]
    lines.append(f"{'Total due':<30} {format_inr(total_due(alerts)):>14}")
    return "\n".join(lines)


def total_due(alerts: list[Alert]) -> int:
    return sum(alert.cycle.expected_amount_paise for alert in alerts)


def goal_percent(goal: Goal) -> int:
    return goal.current_amount_paise * 100 // goal.target_amount_paise


def goal_eta(goal: Goal, result: GoalForecast) -> str:
    if goal.remaining_paise == 0:
        return "reached"
    if result.reached_by is None:
        return "not getting closer"
    eta = f"reached by {result.reached_by:%b %Y}"
    if goal.target_date and result.reached_by > goal.target_date:
        return f"{eta}, later than your target of {goal.target_date:%b %Y}"
    return eta


def month_name(month: str) -> str:
    return f"{month_bounds(month)[0]:%B %Y}"


def long_date(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def _steps_text(next_steps: NextSteps) -> str:
    lines = ["Next steps", next_steps.intro]
    for number, step in enumerate(next_steps.steps, start=1):
        lines += [f"{number}. {step.text}", f"   {step.command}"]
    return "\n".join(lines)


def _describe_change(difference: int) -> str:
    return f"{format_inr(abs(difference))} {'more' if difference > 0 else 'less'}"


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
