"""Load subscriptions with up-to-date cycles, and change their status or price."""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Account,
    AccountType,
    CycleStatus,
    PriceChangeReason,
    Subscription,
    SubscriptionPrice,
    SubscriptionStatus,
)
from app.services.billing import open_new_period, sync_cycles
from app.services.lookup import find_by_name

RUNNING = {SubscriptionStatus.active, SubscriptionStatus.trial}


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
