"""Load subscriptions with up-to-date cycles, add them, and change their status or price."""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Account,
    AccountType,
    CycleStatus,
    ExpenseCategory,
    PriceChangeReason,
    Subscription,
    SubscriptionPrice,
    SubscriptionStatus,
)
from app.schemas import SubscriptionCreate
from app.services.accounts import require_investment
from app.services.billing import add_months, open_new_period, planned_until, sync_cycles
from app.services.lookup import find_by_name

RUNNING = {SubscriptionStatus.active, SubscriptionStatus.trial}
# How far back the first payment of a new subscription can be.
MONTHS_BACK = 12


def synced_subscriptions(session: Session, today: date) -> list[Subscription]:
    subscriptions = list(session.scalars(select(Subscription)))
    for subscription in subscriptions:
        sync_cycles(subscription, today)
    return subscriptions


def synced_subscription(session: Session, name: str, today: date) -> Subscription:
    subscription = find_by_name(session, Subscription, name)
    sync_cycles(subscription, today)
    return subscription


def only_paying_account(session: Session) -> Account:
    """The account to use when none is named. Investments receive money, so they do not count."""
    query = select(Account).where(Account.is_active, Account.type != AccountType.broker)
    accounts = list(session.scalars(query.order_by(Account.name)))
    if len(accounts) != 1:
        names = ", ".join(account.name for account in accounts)
        raise ValueError(f"choose the account that pays with --account. Known: {names or 'none'}")
    return accounts[0]


def add_subscription(session: Session, entry: SubscriptionCreate, today: date) -> Subscription:
    """Start a subscription. The payment on its anchor date is the first one, and not paid yet."""
    first_day = entry.anchor_date
    earliest, end = add_months(today, -MONTHS_BACK), planned_until(today)
    if not earliest <= first_day < end:
        raise ValueError(f"the first payment must be on or after {earliest}, and before {end}")
    if session.scalar(select(Subscription.id).where(Subscription.name == entry.name)):
        raise ValueError(f"{entry.name!r} already exists")

    category = find_by_name(session, ExpenseCategory, entry.category) if entry.category else None
    investment = find_by_name(session, Account, entry.investment) if entry.investment else None
    if investment:
        require_investment(investment)
    subscription = Subscription(
        name=entry.name,
        category=category,
        investment=investment,
        account=find_by_name(session, Account, entry.account),
        billing_interval_count=entry.billing_interval_count,
        billing_interval_unit=entry.billing_interval_unit,
        coverage_months=entry.coverage_months,
        payment_mode=entry.payment_mode,
        status=entry.status,
        prices=[
            # Known from today, so the monthly cost shows before the first payment is due.
            SubscriptionPrice(amount_paise=entry.amount, effective_from=min(first_day, today))
        ],
    )
    session.add(subscription)
    open_new_period(subscription, first_day)
    # Planned from the first payment on, so none that is overdue by now is left out.
    sync_cycles(subscription, min(first_day, today))
    return subscription


def pause(subscription: Subscription, today: date) -> None:
    """Stop billing. Payments missed before the pause are skipped, not owed."""
    if subscription.status not in RUNNING:
        raise ValueError(f"{subscription.name} is already {subscription.status.value}")
    subscription.status = SubscriptionStatus.paused
    for cycle in subscription.cycles:
        if cycle.status == CycleStatus.upcoming and cycle.due_date < today:
            cycle.status = CycleStatus.skipped
    sync_cycles(subscription, today)


def cancel(subscription: Subscription, on: date, reason: str | None, today: date) -> None:
    """Stop billing from a date. Payments due before it are still owed."""
    if subscription.status == SubscriptionStatus.cancelled:
        raise ValueError(f"{subscription.name} is already cancelled")
    subscription.status = SubscriptionStatus.cancelled
    subscription.cancelled_at = on
    subscription.cancellation_reason = reason
    sync_cycles(subscription, today)


def resume(subscription: Subscription, on: date | None, today: date) -> None:
    """Bill again from a date, by default once the time already paid for has run out."""
    if subscription.status in RUNNING:
        raise ValueError(f"{subscription.name} is already running")
    subscription.status = SubscriptionStatus.active
    subscription.cancelled_at = None
    subscription.cancellation_reason = None
    open_new_period(subscription, on or _first_uncovered_day(subscription, today))
    sync_cycles(subscription, today)


def change_price(subscription: Subscription, amount_paise: int, start: date, today: date) -> None:
    """Set the price for payments due from a date. The same date again corrects the amount."""
    latest = subscription.prices[-1]
    if start < latest.effective_from:
        raise ValueError(f"a newer price already starts on {latest.effective_from}")
    if start == latest.effective_from:
        latest.amount_paise = amount_paise
    else:
        is_hike = amount_paise > latest.amount_paise
        latest.effective_to = start - timedelta(days=1)
        subscription.prices.append(
            SubscriptionPrice(
                amount_paise=amount_paise,
                effective_from=start,
                reason=PriceChangeReason.hike if is_hike else PriceChangeReason.plan_change,
            )
        )
    sync_cycles(subscription, today)


def _first_uncovered_day(subscription: Subscription, today: date) -> date:
    paid_until = [c.period_end for c in subscription.cycles if c.status == CycleStatus.paid]
    return max([today, *(day + timedelta(days=1) for day in paid_until)])
