"""What each report contains, and how it looks as text. email_html.py has the email version."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from textwrap import wrap

from app.core.money import format_inr
from app.core.months import month_bounds
from app.models import BillingCycle, LapseImpact, ReserveEntry, Transaction, TxnDirection
from app.services.accounts import ValueEdit
from app.services.alerts import Alert
from app.services.closing import MonthSummary, SetAside
from app.services.goals import GoalProgress
from app.services.insights import Dashboard, MonthInsights
from app.services.reserve import ReserveStep
from app.services.savings import Asset, Savings

LAPSE_NOTES = {
    LapseImpact.data_loss: "you lose data",
    LapseImpact.penalty: "you pay a penalty",
    LapseImpact.service_stops: "the service stops",
    LapseImpact.none: "",
}
# Notes in the reserve's history start below the date and fit in a terminal of the usual width.
NOTE_INDENT, NOTE_WIDTH = " " * 7, 80
SIGNS = {TxnDirection.inflow: "+", TxnDirection.outflow: "-", TxnDirection.transfer: ""}


@dataclass
class Row:
    """`is_overspent` also marks savings that money was taken out of."""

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
    income = _planned_row("Income", summary.income_planned, summary.income_received)
    spending = [
        _planned_row(c.name, c.planned, c.actual, is_overspent=c.actual > c.planned)
        for c in summary.categories
    ]
    reserve = SetAside("Reserve", summary.reserve_planned, summary.reserve_added)
    savings = [
        Row(s.name, [s.planned, s.added, s.added - s.planned], is_overspent=s.added < 0)
        for s in [reserve, *summary.goals, *summary.investments]
    ]
    return [
        Section("Budget", ["Planned", "Actual", "Left"], [income, *spending]),
        Section("Savings", ["Planned", "Added", "Difference"], savings),
    ]


def month_notes(summary: MonthSummary) -> list[str]:
    notes = [f"Unpaid: {c.subscription.name}, due {long_date(c.due_date)}" for c in summary.unpaid]
    return [*_reserve_notes(summary), *notes]


def _reserve_notes(summary: MonthSummary) -> list[str]:
    notes = []
    added = summary.reserve_added
    if added < 0:
        notes.append(
            f"You used {format_inr(-added)} more than you received, so the reserve pays for it."
        )
    if added > 0:
        note = f"Left over for the reserve: {format_inr(added)}"
        if 0 < summary.flexible_received <= added:
            note += f", including {format_inr(summary.flexible_received)} of flexible income"
        notes.append(note)
    if summary.reserve_spent:
        notes.append(f"Paid from the reserve: {format_inr(summary.reserve_spent)}")
    return notes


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
    blocks = [
        changes,
        _savings_block(insights.savings),
        _goal_block(insights.goals),
        _payment_block(insights.large_payments),
    ]
    return [block for block in blocks if block.lines]


def _goal_block(goals: list[GoalProgress]) -> Block:
    return Block("Goal progress", [(p.goal.name, f"{p.percent}%, {goal_eta(p)}") for p in goals])


def _savings_block(savings: Savings) -> Block:
    lines = [("Reserve", format_inr(savings.reserve))]
    lines += [
        (p.goal.name, f"{format_inr(p.saved)}, {_share_of_goal(p)}") for p in savings.set_aside
    ]
    lines += [(asset.name, _describe_asset(asset)) for asset in savings.assets]
    if len(lines) > 1:
        lines.append(("Total", format_inr(savings.total)))
    return Block("Savings and investments", lines)


def _describe_asset(asset: Asset) -> str:
    details = format_inr(asset.value)
    if asset.holding and asset.holding.edits:
        edit = asset.holding.edits[-1]
        percent = signed_percent(edit.value, edit.before)
        details += f", last edit {percent}" if percent else ""
    if asset.progress:
        details += f", {_share_of_goal(asset.progress)}"
    return details


def _share_of_goal(progress: GoalProgress) -> str:
    return f"{progress.percent}% of its goal, {goal_eta(progress)}"


def _of_target(progress: GoalProgress) -> str:
    target = format_inr(progress.goal.target_amount_paise)
    return f"{progress.percent}% of {target}, {goal_eta(progress)}"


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
    if insights.is_closed:
        advice = reserve_advice(insights.savings)
        if advice:
            return NextSteps(f"{month} is closed. Your reserve can do more:", [advice])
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
    steps.append(
        Step(
            "Does everything look right? Close the month. This is final, so do it last.",
            f"pennywise close {insights.month}",
        )
    )
    return NextSteps(f"Before you close {month}:", steps)


def reserve_advice(savings: Savings) -> Step | None:
    """What to do with the reserve: fill the emergency fund first, then try new investments."""
    if savings.reserve <= 0:
        return None
    held = format_inr(savings.reserve)
    fund = savings.unfinished_fund
    if fund:
        return Step(
            f"The reserve holds {held}, and {fund.goal.name} is at {fund.percent}%. "
            "Build that up first.",
            f'pennywise reserve give AMOUNT --goal "{fund.goal.name}"',
        )
    if not any(asset.holding for asset in savings.assets):
        return Step(
            f"The reserve holds {held}. You could try an investment with a part of it. "
            "Add one first.",
            'pennywise invest add "NAME"',
        )
    return Step(
        f"The reserve holds {held}. You could try an investment with a part of it.",
        'pennywise reserve give AMOUNT --invest "NAME" --account "YOUR BANK"',
    )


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
    details = [
        _savings_block(dashboard.savings),
        _goal_block(dashboard.goals),
        _payment_block(dashboard.large_payments),
    ]
    blocks += [_block_text(block) for block in details if block.lines]
    advice = reserve_advice(dashboard.savings)
    if advice:
        blocks.append(f"What to do next\n{advice.text}\n  {advice.command}")
    return "\n\n".join(blocks)


def _month_so_far(dashboard: Dashboard) -> str:
    if dashboard.spent is None or dashboard.planned is None:
        return "There is no saved plan yet. Add one with: pennywise plan save FILE"
    return headline(dashboard.spent, dashboard.planned)


def _block_text(block: Block) -> str:
    return "\n".join([block.title, *(f"{name:<30}{details}" for name, details in block.lines)])


def savings_text(savings: Savings) -> str:
    """The three parts of your savings: the reserve, goals and investments."""
    blocks = [_amount_line("Reserve", savings.reserve)]
    if savings.set_aside:
        lines = [_amount_line(p.goal.name, p.saved, _of_target(p)) for p in savings.set_aside]
        blocks.append("\n".join(["Goals", *lines]))
    if savings.assets:
        lines = [line for asset in savings.assets for line in _asset_lines(asset)]
        blocks.append("\n".join(["Investments", *lines]))
    total = _amount_line("Total", savings.total)
    blocks.append(f"{total}\nWhat you save up to buy has its own list: pennywise goal list")
    return "\n\n".join([*blocks, *_link_hint(savings)])


def _link_hint(savings: Savings) -> list[str]:
    """A goal and an account that may be the same money, which then counts twice in the total."""
    goals = [asset.name for asset in savings.assets if asset.holding is None]
    accounts = [asset.name for asset in savings.assets if asset.holding and not asset.progress]
    if not goals or not accounts:
        return []
    return [
        "Is the money of a goal kept in one of the accounts above? Link them, so it counts once:\n"
        f'pennywise goal edit "{goals[0]}" --account "{accounts[0]}"'
    ]


def _asset_lines(asset: Asset) -> list[str]:
    """An investment with its last edit, and below it the goal it is meant for."""
    if asset.holding is None:
        return [_amount_line(asset.name, asset.value, _of_target(asset.progress))]
    edits = asset.holding.edits
    last_edit = f"edited {describe_edit(edits[-1])}" if edits else ""
    lines = [_amount_line(asset.name, asset.value, last_edit)]
    if asset.progress:
        lines.append(f"  for {asset.progress.goal.name}: {_of_target(asset.progress)}")
    return lines


def _amount_line(name: str, amount: int, details: str = "") -> str:
    return f"{name:<30}{format_inr(amount):>15}  {details}".rstrip()


def describe_edit(edit: ValueEdit) -> str:
    """When the value was changed, by how much and why."""
    details = f"{edit.day}  {signed_change(edit.value, edit.before)}"
    return f"{details}  {edit.note}" if edit.note else details


def alert_report(alerts: list[Alert], today: date) -> str:
    if not alerts:
        return ""
    lines = [_describe_alert(alert, today) for alert in alerts]
    lines.append(f"{'Total due':<30} {format_inr(total_due(alerts)):>14}")
    return "\n".join(lines)


def total_due(alerts: list[Alert]) -> int:
    return sum(alert.cycle.expected_amount_paise for alert in alerts)


def goal_eta(progress: GoalProgress) -> str:
    if progress.is_reached:
        return "reached"
    if progress.reached_by is None:
        return "not getting closer"
    eta = f"reached by {progress.reached_by:%b %Y}"
    target_date = progress.goal.target_date
    if target_date and progress.reached_by > target_date:
        return f"{eta}, later than your target of {target_date:%b %Y}"
    return eta


def describe_transaction(transaction: Transaction) -> str:
    amount = SIGNS[transaction.direction] + format_inr(transaction.amount_paise)
    details = [transaction_target(transaction), f"[{transaction.account.name}]"]
    if transaction.description:
        details.append(transaction.description)
    if transaction.reserve_entry:
        details.append("(from the reserve)")
    if transaction.spread_months:
        details.append(f"(spread over {transaction.spread_months} months)")
    details += [f"#{tag}" for tag in transaction.tags or []]
    return f"{transaction.id:>5}  {transaction.txn_date}  {amount:>15}  {'  '.join(details)}"


def reserve_history_text(steps: list[ReserveStep]) -> str:
    """One line per entry, with its note below it so that a long one leaves the columns intact."""
    lines = [f"{'No.':>5}  {'Date':<10}  {'Change':>14}  {'Reserve':>14}"]
    for step in steps:
        entry = step.entry
        change, balance = _signed_inr(entry.amount_paise), format_inr(step.balance)
        reason = _reserve_reason(entry) or "entered by hand"
        lines.append(f"{entry.id:>5}  {entry.entry_date}  {change:>14}  {balance:>14}  {reason}")
        lines += wrap(
            _reserve_note(entry),
            NOTE_WIDTH,
            initial_indent=NOTE_INDENT,
            subsequent_indent=NOTE_INDENT,
        )
    return "\n".join(lines)


def describe_reserve_entry(entry: ReserveEntry) -> str:
    """Where the money came from or went, and why."""
    details = [_reserve_reason(entry), _reserve_note(entry)]
    return "  ".join(filter(None, details)) or "entered by hand"


def _reserve_note(entry: ReserveEntry) -> str:
    """An expense has its own description, so its entry has no note."""
    expense = entry.transaction
    if expense and expense.direction == TxnDirection.outflow:
        return expense.description or ""
    return entry.note or ""


def _reserve_reason(entry: ReserveEntry) -> str:
    if entry.month:
        result = "left over" if entry.amount_paise > 0 else "used more than it received"
        return f"{month_name(entry.month)} {result}"
    if entry.contribution:
        return f"{'from' if entry.amount_paise > 0 else 'to'} {entry.contribution.goal.name}"
    if entry.transaction:
        return transaction_target(entry.transaction)
    return ""


def transaction_target(transaction: Transaction) -> str:
    """What the money was for, or where it came from or went."""
    if transaction.income_source:
        return transaction.income_source.name
    if transaction.counter_account:
        sip = f"{transaction.subscription.name} " if transaction.subscription else ""
        return f"{sip}to {transaction.counter_account.name}"
    if transaction.subscription:
        return transaction.subscription.name
    return transaction.category.name


def signed_percent(now: int, before: int) -> str:
    """Such as +12% or -5%. Empty when there is nothing to compare with."""
    if before <= 0:
        return ""
    percent = round((now - before) * 100 / before)
    return f"{percent:+d}%" if percent else "0%"


def signed_change(now: int, before: int) -> str:
    """Such as +₹120.00 (+12%)."""
    amount = _signed_inr(now - before)
    percent = signed_percent(now, before)
    return f"{amount} ({percent})" if percent else amount


def _signed_inr(paise: int) -> str:
    return f"{'+' if paise > 0 else ''}{format_inr(paise)}"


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
