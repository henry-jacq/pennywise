"""Track savings goals and estimate when they are reached. `today` is always passed in."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.core.months import month_of
from app.models import Goal, GoalContribution, GoalKind
from app.services.billing import add_months
from app.services.reserve import add_to_reserve

# Recent enough to notice a change of pace, long enough to smooth out one odd month.
PACE_MONTHS = 3


@dataclass
class GoalProgress:
    """`saved` is what was added to the goal, or what its linked account is worth."""

    goal: Goal
    saved: int
    monthly_paise: int
    is_planned_pace: bool
    reached_by: date | None

    @property
    def percent(self) -> int:
        return self.saved * 100 // self.goal.target_amount_paise

    @property
    def is_reached(self) -> bool:
        return self.saved >= self.goal.target_amount_paise


def contribute(goal: Goal, amount_paise: int, day: date) -> GoalContribution:
    """Add to a goal, or take out when the amount is negative."""
    if goal.account:
        raise ValueError(_transfer_hint(goal.name, goal.account.name, amount_paise))
    balance = goal.current_amount_paise + amount_paise
    if balance < 0:
        raise ValueError(f"{goal.name} does not hold that much")
    goal.current_amount_paise = balance
    contribution = GoalContribution(month=month_of(day), amount_paise=amount_paise)
    goal.contributions.append(contribution)
    return contribution


def above_target(goal: Goal, target_paise: int) -> int:
    """What an emergency fund would hold above a new target. Other goals keep what they have."""
    if goal.kind != GoalKind.emergency_fund:
        return 0
    return max(0, goal.current_amount_paise - target_paise)


def change_target(
    session: Session, goal: Goal, target_paise: int, today: date, note: str | None
) -> None:
    """What an emergency fund holds above a new target goes to the reserve, with the reason."""
    extra = above_target(goal, target_paise)
    goal.target_amount_paise = target_paise
    if not extra:
        return
    if not note or not note.strip():
        raise ValueError("say why the target is lower, with --note")
    goal.current_amount_paise -= extra
    goal.contributions.append(
        GoalContribution(
            month=month_of(today),
            amount_paise=-extra,
            reserve_entry=add_to_reserve(session, extra, today, note.strip()),
        )
    )


def remove_contribution(session: Session, contribution: GoalContribution) -> None:
    """Take an entry back. A linked goal holds what its account is worth, so only the entry goes."""
    goal = contribution.goal
    if goal.account is None:
        if goal.current_amount_paise < contribution.amount_paise:
            raise ValueError(f"{goal.name} no longer holds that much")
        goal.current_amount_paise -= contribution.amount_paise
    session.delete(contribution)


def observed_pace(contributions: Iterable[GoalContribution], today: date) -> int | None:
    """Average contribution over recent months, or None before the first one."""
    this_month = month_of(today)
    by_month = _added_by_month(c for c in contributions if c.month <= this_month)
    if not by_month:
        return None

    # This month only counts once something is added, as there is still time to do so.
    skip = 0 if this_month in by_month else 1
    recent = [month_of(add_months(today, -skip - offset)) for offset in range(PACE_MONTHS)]
    counted = [month for month in recent if month >= min(by_month)]
    return sum(by_month[month] for month in counted) // len(counted)


def _added_by_month(contributions: Iterable[GoalContribution]) -> Counter[str]:
    """What was set aside each month. Using the money later does not mean you save more slowly.

    Taking out exactly what was added in the same month undoes a wrong entry, so neither counts.
    """
    entries = [(c.month, c.amount_paise) for c in contributions]
    added = Counter(entry for entry in entries if entry[1] > 0)
    added -= Counter((month, -amount) for month, amount in entries if amount < 0)
    by_month: Counter[str] = Counter()
    for (month, amount), count in added.items():
        by_month[month] += amount * count
    return by_month


def forecast(goal: Goal, saved: int, today: date) -> GoalProgress:
    """Uses the actual pace, or the planned one before the first contribution."""
    observed = observed_pace(goal.contributions, today)
    pace = goal.monthly_contribution_paise if observed is None else observed
    months = _months_until(goal.target_amount_paise - saved, pace)
    return GoalProgress(
        goal=goal,
        saved=saved,
        monthly_paise=pace,
        is_planned_pace=observed is None,
        reached_by=None if months is None else add_months(today.replace(day=1), months),
    )


def _months_until(missing: int, pace: int) -> int | None:
    if missing <= 0:
        return 0
    if pace <= 0:
        return None
    return -(-missing // pace)  # rounded up


def _transfer_hint(goal: str, account: str, amount_paise: int) -> str:
    source, target = ("YOUR BANK", account) if amount_paise > 0 else (account, "YOUR BANK")
    return (
        f"{goal} is kept in {account}, so record the money that moved: "
        f'pennywise tx add AMOUNT --to "{target}" --account "{source}"'
    )
