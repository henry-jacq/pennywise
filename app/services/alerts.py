"""Rank payments that need attention by what breaks if they are missed."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from app.models import BillingCycle, LapseImpact, Subscription
from app.services.billing import next_open_cycle

WORST_FIRST = [
    LapseImpact.data_loss,
    LapseImpact.penalty,
    LapseImpact.service_stops,
    LapseImpact.none,
]


@dataclass
class Alert:
    subscription: Subscription
    cycle: BillingCycle

    @property
    def last_safe_day(self) -> date:
        return self.cycle.due_date + timedelta(days=self.subscription.grace_days)


def payment_alerts(subscriptions: Iterable[Subscription], today: date) -> list[Alert]:
    """Each subscription's oldest unpaid payment, once its reminder period has started."""
    alerts = []
    for subscription in subscriptions:
        cycle = next_open_cycle(subscription)
        reminder = timedelta(days=subscription.reminder_days_before)
        if cycle and cycle.due_date - reminder <= today:
            alerts.append(Alert(subscription, cycle))
    return sorted(
        alerts,
        key=lambda alert: (
            WORST_FIRST.index(alert.subscription.lapse_impact),
            alert.last_safe_day,
        ),
    )
