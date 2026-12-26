"""Runs sync_cycles() against Postgres."""

import unittest
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.models import (
    Account,
    CategoryKind,
    ExpenseCategory,
    PaymentMode,
    Subscription,
    SubscriptionPrice,
    SubscriptionStatus,
)
from app.services.billing import sync_cycles
from tests.database import DatabaseTestCase

TODAY = date(2030, 1, 15)


class SyncCyclesDatabaseTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.session.add(
            Subscription(
                name="Magazine",
                account=Account(name="Example Bank"),
                category=ExpenseCategory(name="Entertainment", kind=CategoryKind.discretionary),
                anchor_date=date(2030, 1, 10),
                coverage_months=Decimal(1),
                payment_mode=PaymentMode.card,
                prices=[SubscriptionPrice(amount_paise=100, effective_from=date(2030, 1, 10))],
            )
        )

    def sync_as(self, status: SubscriptionStatus, today: date) -> list[date]:
        """Change the status, sync, and return the due dates read back from the database."""
        self.session.flush()
        self.session.expire_all()
        subscription = self.session.scalars(select(Subscription)).one()
        subscription.status = status
        sync_cycles(subscription, today)
        self.session.flush()
        self.session.expire_all()
        return [cycle.due_date for cycle in subscription.cycles]

    def test_pause_and_resume_are_saved(self):
        self.assertEqual(len(self.sync_as(SubscriptionStatus.active, TODAY)), 19)
        self.assertEqual(self.sync_as(SubscriptionStatus.paused, TODAY), [date(2030, 1, 10)])

        resumed = self.sync_as(SubscriptionStatus.active, date(2030, 4, 15))
        self.assertEqual(resumed[:2], [date(2030, 1, 10), date(2030, 5, 10)])


if __name__ == "__main__":
    unittest.main()
