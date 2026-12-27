"""Track savings goals and estimate when they are reached. `today` is always passed in."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from app.core.months import month_of
from app.models import Goal, GoalContribution
from app.services.billing import add_months

# Recent enough to notice a change of pace, long enough to smooth out one odd month.
PACE_MONTHS = 3


@dataclass
class GoalForecast:
    monthly_paise: int
    is_planned_pace: bool
    reached_by: date | None


def contribute(goal: Goal, amount_paise: int, day: date) -> GoalContribution:
    """Add to a goal, or take out when the amount is negative."""
    balance = goal.current_amount_paise + amount_paise
    if balance < 0:
        raise ValueError(f"{goal.name} does not hold that much")
    goal.current_amount_paise = balance
    contribution = GoalContribution(month=month_of(day), amount_paise=amount_paise)
    goal.contributions.append(contribution)
    return contribution


def observed_pace(contributions: Iterable[GoalContribution], today: date) -> int | None:
    """Average contribution over recent months, or None before the first one."""
    by_month: Counter[str] = Counter()
    for contribution in contributions:
        by_month[contribution.month] += contribution.amount_paise
    if not by_month:
        return None

    # This month only counts once something is added, as there is still time to do so.
    skip = 0 if month_of(today) in by_month else 1
    recent = [month_of(add_months(today, -skip - offset)) for offset in range(PACE_MONTHS)]
    counted = [month for month in recent if month >= min(by_month)]
    return sum(by_month[month] for month in counted) // len(counted)


def forecast(goal: Goal, today: date) -> GoalForecast:
    observed = observed_pace(goal.contributions, today)
    months = goal.months_to_target(observed)
    return GoalForecast(
        monthly_paise=goal.monthly_contribution_paise if observed is None else observed,
        is_planned_pace=observed is None,
        reached_by=None if months is None else add_months(today.replace(day=1), months),
    )
