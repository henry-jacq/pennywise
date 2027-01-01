"""Plans billing cycles and works out what they cost. Pure: `today` is always passed in."""

import calendar
from collections.abc import Iterable, Iterator
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal

from app.core.money import split_evenly
from app.models import (
    BillingCycle,
    BillingIntervalUnit,
    CycleStatus,
    Subscription,
    SubscriptionStatus,
)

HORIZON_MONTHS = 18
STOPPED = {
    SubscriptionStatus.paused,
    SubscriptionStatus.lapsed,
    SubscriptionStatus.cancelled,
}
NOT_CHARGED = {CycleStatus.skipped, CycleStatus.missed, CycleStatus.refunded}


def add_months(day: date, months: int) -> date:
    """Move by whole months, using the last day when the target month is shorter."""
    years, month_index = divmod(day.month - 1 + months, 12)
    year, month = day.year + years, month_index + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def planned_until(today: date) -> date:
    return add_months(today, HORIZON_MONTHS)


def sync_cycles(subscription: Subscription, today: date) -> None:
    """Bring the cycles in line with the subscription's cadence, price and status.

    Settled cycles are never touched. Unpaid past cycles keep their dates. Dates that
    passed without a cycle, such as during a pause, are not filled in later.
    """
    end = _billing_end(subscription, today)
    history, replaceable = _split_cycles(subscription.cycles, min(today, end))

    for cycle in history:
        if cycle.status == CycleStatus.upcoming:
            cycle.expected_amount_paise = _price_on(subscription, cycle.due_date)

    start = _first_open_date(subscription.anchor_date, history, today)
    next_index = history[-1].cycle_index + 1 if history else 1
    # Rows are reused in order, so an unchanged plan writes nothing to the database.
    for due, period_end in _billing_periods(subscription, start, end):
        price = _price_on(subscription, due)
        cycle = replaceable.pop(0) if replaceable else _new_cycle(subscription, due, price, today)
        cycle.cycle_index = next_index
        cycle.due_date = due
        cycle.period_start = due
        cycle.period_end = period_end
        cycle.expected_amount_paise = price
        # Attached only once complete: the price lookup can make SQLAlchemy save early.
        if cycle not in subscription.cycles:
            subscription.cycles.append(cycle)
        next_index += 1

    for cycle in replaceable:
        subscription.cycles.remove(cycle)


def next_open_cycle(subscription: Subscription) -> BillingCycle | None:
    """The oldest payment that has not been made yet."""
    open_cycles = [c for c in subscription.cycles if c.status == CycleStatus.upcoming]
    return min(open_cycles, key=lambda cycle: cycle.due_date, default=None)


def mark_paid(cycle: BillingCycle, amount_paise: int, paid_on: date) -> None:
    cycle.status = CycleStatus.paid
    cycle.actual_amount_paise = amount_paise
    cycle.paid_on = paid_on
    if paid_on > cycle.due_date:
        _restart_schedule(cycle, paid_on)


def open_new_period(subscription: Subscription, start: date) -> None:
    """Start a new schedule with an unpaid cycle on the given date."""
    last = subscription.cycles[-1] if subscription.cycles else None
    if last and start <= last.period_start:
        raise ValueError(f"the date must be after {last.period_start}")
    price = _price_on(subscription, start)
    subscription.anchor_date = start
    subscription.cycles.append(
        BillingCycle(
            cycle_index=last.cycle_index + 1 if last else 1,
            status=CycleStatus.upcoming,
            due_date=start,
            period_start=start,
            period_end=_add_intervals(subscription, 1) - timedelta(days=1),
            expected_amount_paise=price,
        )
    )


def mark_unpaid(cycle: BillingCycle) -> None:
    cycle.status = CycleStatus.upcoming
    cycle.actual_amount_paise = None
    cycle.paid_on = None
    if cycle.period_start != cycle.due_date:  # it was paid late, which moved the schedule
        _restart_schedule(cycle, cycle.due_date)


def spread_cost(amount_paise: int, coverage_months: Decimal) -> list[int]:
    """Split a payment over the months it covers. A part month comes last and costs less."""
    months = int(coverage_months.to_integral_value(rounding=ROUND_CEILING))
    if months == coverage_months:
        return split_evenly(amount_paise, months)
    full_month = int(amount_paise // coverage_months)
    return [full_month] * (months - 1) + [amount_paise - full_month * (months - 1)]


def monthly_shares(cycle: BillingCycle) -> list[tuple[date, int]]:
    """The first day of each month a payment covers, with that month's share of the cost."""
    first_day = cycle.period_start.replace(day=1)
    shares = spread_cost(_amount(cycle), cycle.subscription.coverage_months)
    return [(add_months(first_day, offset), share) for offset, share in enumerate(shares)]


def cash_by_month(subscriptions: Iterable[Subscription], year: int) -> list[int]:
    """What leaves the account each month, January first."""
    totals = [0] * 12
    for subscription in subscriptions:
        for cycle in _charged_cycles(subscription):
            day = cycle.paid_on or cycle.due_date
            if day.year == year:
                totals[day.month - 1] += _amount(cycle)
    return totals


def cost_by_month(subscriptions: Iterable[Subscription], year: int) -> list[int]:
    """Each payment spread over the months it covers, January first. An investment is no cost."""
    totals = [0] * 12
    for subscription in subscriptions:
        if subscription.investment_id:
            continue
        for cycle in _charged_cycles(subscription):
            for first_day, share in monthly_shares(cycle):
                if first_day.year == year:
                    totals[first_day.month - 1] += share
    return totals


def _billing_end(subscription: Subscription, today: date) -> date:
    """The first date that is no longer billed."""
    horizon = planned_until(today)
    is_stopped = subscription.status in STOPPED and subscription.cancelled_at is None
    if is_stopped and not subscription.cycles:
        # Loaded as stopped, but not since when. Only the last payment is certain.
        return subscription.anchor_date + timedelta(days=1)
    if subscription.status == SubscriptionStatus.cancelled:
        return min(subscription.cancelled_at or today, horizon)
    if subscription.status in (SubscriptionStatus.paused, SubscriptionStatus.lapsed):
        return today
    return horizon


def _restart_schedule(first: BillingCycle, start: date) -> None:
    """Start this cycle's period on the given date and move the unpaid cycles after it."""
    subscription = first.subscription
    later = [c for c in subscription.cycles if c.cycle_index > first.cycle_index]
    if any(cycle.status != CycleStatus.upcoming for cycle in later):
        return  # a newer cycle is already settled, so the schedule has moved on

    subscription.anchor_date = start
    first.period_start = start
    first.period_end = _add_intervals(subscription, 1) - timedelta(days=1)
    for step, cycle in enumerate(later, start=1):
        cycle.due_date = _add_intervals(subscription, step)
        cycle.period_start = cycle.due_date
        cycle.period_end = _add_intervals(subscription, step + 1) - timedelta(days=1)


def _split_cycles(
    cycles: list[BillingCycle], cutoff: date
) -> tuple[list[BillingCycle], list[BillingCycle]]:
    """Separate cycles to keep from open ones, due from the cutoff, that can be replanned."""
    settled = [c.cycle_index for c in cycles if c.status != CycleStatus.upcoming]
    last_settled = max(settled, default=0)
    history: list[BillingCycle] = []
    replaceable: list[BillingCycle] = []
    for cycle in cycles:
        if cycle.cycle_index > last_settled and cycle.due_date >= cutoff:
            replaceable.append(cycle)
        else:
            history.append(cycle)
    return history, replaceable


def _first_open_date(anchor: date, history: list[BillingCycle], today: date) -> date:
    # A late payment starts its period after the due date, so compare period starts.
    if not history or history[-1].period_start < anchor:
        return anchor
    return max(today, history[-1].period_start + timedelta(days=1))


def _billing_periods(
    subscription: Subscription, start: date, end: date
) -> Iterator[tuple[date, date]]:
    """Yield the due date and last day of each period due from start up to, not including, end."""
    # Counting from the anchor keeps a payment on the 31st from drifting to the 28th.
    step = 0
    due = subscription.anchor_date
    while due < end:
        step += 1
        next_due = _add_intervals(subscription, step)
        if due >= start:
            yield due, next_due - timedelta(days=1)
        due = next_due


def _add_intervals(subscription: Subscription, intervals: int) -> date:
    anchor = subscription.anchor_date
    count = subscription.billing_interval_count * intervals
    match subscription.billing_interval_unit:
        case BillingIntervalUnit.day:
            return anchor + timedelta(days=count)
        case BillingIntervalUnit.week:
            return anchor + timedelta(weeks=count)
        case BillingIntervalUnit.month:
            return add_months(anchor, count)
        case BillingIntervalUnit.year:
            return add_months(anchor, count * 12)


def _new_cycle(
    subscription: Subscription, due: date, price: int, today: date
) -> BillingCycle:
    # The anchor is the date of the last payment, so that cycle is already paid.
    if due == subscription.anchor_date and due <= today:
        return BillingCycle(status=CycleStatus.paid, paid_on=due, actual_amount_paise=price)
    return BillingCycle(status=CycleStatus.upcoming)


def _price_on(subscription: Subscription, day: date) -> int:
    price = subscription.current_price_paise(day)
    if price is None:
        raise ValueError(f"{subscription.name} has no price for {day}")
    return price


def _charged_cycles(subscription: Subscription) -> list[BillingCycle]:
    return [c for c in subscription.cycles if c.status not in NOT_CHARGED]


def _amount(cycle: BillingCycle) -> int:
    if cycle.actual_amount_paise is not None:
        return cycle.actual_amount_paise
    return cycle.expected_amount_paise
