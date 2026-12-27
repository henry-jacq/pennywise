"""What each report contains, and how it looks as text. email_html.py has the email version."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from app.core.money import format_inr
from app.core.months import month_bounds
from app.models import BillingCycle, Goal, LapseImpact, Transaction, TxnDirection
from app.services.alerts import Alert
from app.services.closing import MonthSummary
from app.services.goals import GoalForecast
from app.services.insights import Dashboard, MonthInsights

LAPSE_NOTES = {
    LapseImpact.data_loss: "you lose data",
    LapseImpact.penalty: "you pay a penalty",
    LapseImpact.service_stops: "the service stops",
    LapseImpact.none: "",
}
SIGNS = {TxnDirection.inflow: "+", TxnDirection.outflow: "-", TxnDirection.transfer: ""}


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
    return [*_left_over_note(summary), *notes]


def _left_over_note(summary: MonthSummary) -> list[str]:
    total = summary.left_over + summary.flexible_received
    if total < 0:
        return [f"You used {format_inr(-total)} more than you received."]
    if total == 0:
        return []
    note = f"Left over: {format_inr(total)}"
    if summary.flexible_received:
        note += f", including {format_inr(summary.flexible_received)} of flexible income"
    return [note]


def month_report(summary: MonthSummary) -> str:
    blocks = [_section_text(section) for section in month_sections(summary)]
    blocks.append("\n".join(month_notes(summary)))
    return "\n\n".join(blocks).rstrip()


def headline(spent: int, planned: int) -> str:
    left = planned - spent
    if left < 0:
        return (
            f"You spent {format_inr(spent)}, which is {format_inr(-left)} more than "
            f"the {format_inr(planned)} you planned."
        )
    return (
        f"You spent {format_inr(spent)} of the {format_inr(planned)} you planned, "
        f"so {format_inr(left)} is left."
    )


def insight_blocks(insights: MonthInsights) -> list[Block]:
    """Blocks without lines are left out."""
    changes = Block(
        f"Compared with {month_name(insights.previous_month)}",
        [(change.name, _describe_change(change.difference)) for change in insights.changes],
    )
    blocks = [changes, _goal_block(insights.goals), _payment_block(insights.large_payments)]
    return [block for block in blocks if block.lines]


def _goal_block(goals: list[tuple[Goal, GoalForecast]]) -> Block:
    lines = [
        (goal.name, f"{goal_percent(goal)}%, {goal_eta(goal, result)}") for goal, result in goals
    ]
    return Block("Goal progress", lines)


def _payment_block(cycles: list[BillingCycle]) -> Block:
    lines = [
        (
            cycle.subscription.name,
            f"{format_inr(cycle.expected_amount_paise)} on {long_date(cycle.due_date)}",
        )
        for cycle in cycles
    ]
    return Block("Large payments ahead", lines)


def next_steps(insights: MonthInsights) -> NextSteps:
    month = month_name(insights.month)
    if insights.is_closed and insights.to_assign > 0:
        give = Step(
            f"Give the left over {format_inr(insights.to_assign)} to a goal or an envelope.",
            'pennywise assign AMOUNT --goal "NAME"',
        )
        return NextSteps(f"{month} is closed. One thing is left to do:", [give])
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
    blocks = [headline(insights.spent, insights.planned), month_report(summary)]
    blocks += [_block_text(block) for block in insight_blocks(insights)]
    blocks.append(_steps_text(next_steps(insights)))
    return "\n\n".join(blocks)


def dashboard_text(dashboard: Dashboard, today: date) -> str:
    alerts = alert_report(dashboard.alerts, today) or "Nothing needs attention."
    blocks = [
        f"{month_name(dashboard.month)} so far\n{_month_so_far(dashboard)}",
        f"Payments that need attention\n{alerts}",
    ]
    for block in (_goal_block(dashboard.goals), _payment_block(dashboard.large_payments)):
        if block.lines:
            blocks.append(_block_text(block))
    if dashboard.to_assign > 0:
        amount = format_inr(dashboard.to_assign)
        blocks.append(f"Money to assign\n{amount} is left over. See: pennywise assign")
    return "\n\n".join(blocks)


def _month_so_far(dashboard: Dashboard) -> str:
    if dashboard.spent is None or dashboard.planned is None:
        return "There is no saved plan yet. Add one with: pennywise plan save FILE"
    return headline(dashboard.spent, dashboard.planned)


def _block_text(block: Block) -> str:
    return "\n".join([block.title, *(f"{name:<30}{details}" for name, details in block.lines)])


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


def describe_transaction(transaction: Transaction) -> str:
    amount = SIGNS[transaction.direction] + format_inr(transaction.amount_paise)
    details = [transaction_target(transaction), f"[{transaction.account.name}]"]
    if transaction.description:
        details.append(transaction.description)
    if transaction.spread_months:
        details.append(f"(spread over {transaction.spread_months} months)")
    details += [f"#{tag}" for tag in transaction.tags or []]
    return f"{transaction.id:>5}  {transaction.txn_date}  {amount:>15}  {'  '.join(details)}"


def transaction_target(transaction: Transaction) -> str:
    """What the money was for, or where it came from or went."""
    if transaction.income_source:
        return transaction.income_source.name
    if transaction.counter_account:
        return f"to {transaction.counter_account.name}"
    if transaction.envelope:
        return f"{transaction.envelope.name} (envelope)"
    if transaction.subscription:
        return transaction.subscription.name
    return transaction.category.name


def describe_gain(put_in: int, value: int) -> str:
    gain = value - put_in
    percent = f" ({gain * 100 / put_in:+.1f}%)" if put_in > 0 else ""
    return f"{'+' if gain > 0 else ''}{format_inr(gain)}{percent}"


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
