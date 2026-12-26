import unittest
from datetime import date
from decimal import Decimal

from app.models import (
    BillingIntervalUnit,
    CycleStatus,
    PriceChangeReason,
    Subscription,
    SubscriptionPrice,
    SubscriptionStatus,
)
from app.services.billing import mark_paid, next_open_cycle, sync_cycles
from app.services.subscriptions import cancel, change_price, pause, resume

ANCHOR = date(2030, 1, 10)
TODAY = date(2030, 1, 15)


class SubscriptionChangeTest(unittest.TestCase):
    def setUp(self):
        self.subscription = Subscription(
            name="Magazine",
            anchor_date=ANCHOR,
            billing_interval_count=1,
            billing_interval_unit=BillingIntervalUnit.month,
            coverage_months=Decimal(1),
            status=SubscriptionStatus.active,
            prices=[SubscriptionPrice(amount_paise=10_000, effective_from=ANCHOR)],
        )
        sync_cycles(self.subscription, TODAY)

    def open_dates(self) -> list[date]:
        cycles = self.subscription.cycles
        return [cycle.due_date for cycle in cycles if cycle.status == CycleStatus.upcoming]

    def test_pause_skips_missed_payments(self):
        today = date(2030, 3, 15)
        sync_cycles(self.subscription, today)
        pause(self.subscription, today)

        self.assertEqual(self.open_dates(), [])
        statuses = [cycle.status for cycle in self.subscription.cycles]
        self.assertEqual(statuses, [CycleStatus.paid, CycleStatus.skipped, CycleStatus.skipped])

    def test_resume_waits_until_paid_time_runs_out(self):
        pause(self.subscription, TODAY)
        resume(self.subscription, None, date(2030, 1, 20))

        self.assertEqual(self.open_dates()[:2], [date(2030, 2, 10), date(2030, 3, 10)])

    def test_resume_after_paid_time_starts_today_unpaid(self):
        pause(self.subscription, TODAY)
        today = date(2030, 5, 20)
        resume(self.subscription, None, today)

        self.assertEqual(self.open_dates()[:2], [today, date(2030, 6, 20)])
        self.assertEqual([c.cycle_index for c in self.subscription.cycles[:3]], [1, 2, 3])

        mark_paid(next_open_cycle(self.subscription), 10_000, today)
        sync_cycles(self.subscription, today)
        self.assertEqual(self.open_dates()[0], date(2030, 6, 20))

    def test_resume_on_a_past_or_future_date(self):
        today = date(2030, 5, 20)
        for start, following in [
            (date(2030, 5, 5), date(2030, 6, 5)),
            (date(2030, 6, 1), date(2030, 7, 1)),
        ]:
            with self.subTest(start=start):
                self.setUp()
                pause(self.subscription, TODAY)
                resume(self.subscription, start, today)
                self.assertEqual(self.open_dates()[:2], [start, following])

    def test_resume_cannot_overlap_history(self):
        pause(self.subscription, TODAY)

        with self.assertRaisesRegex(ValueError, "must be after 2030-01-10"):
            resume(self.subscription, ANCHOR, TODAY)

    def test_cancel_keeps_earlier_debt_and_can_be_undone(self):
        today = date(2030, 3, 15)
        sync_cycles(self.subscription, today)
        cancel(self.subscription, date(2030, 3, 1), "too expensive", today)

        self.assertEqual(self.open_dates(), [date(2030, 2, 10)])
        self.assertEqual(self.subscription.cancellation_reason, "too expensive")

        resume(self.subscription, None, today)
        self.assertEqual(self.subscription.status, SubscriptionStatus.active)
        self.assertIsNone(self.subscription.cancelled_at)
        self.assertEqual(self.open_dates()[:2], [date(2030, 2, 10), today])

    def test_changes_that_make_no_sense_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "already running"):
            resume(self.subscription, None, TODAY)
        pause(self.subscription, TODAY)
        with self.assertRaisesRegex(ValueError, "already paused"):
            pause(self.subscription, TODAY)
        cancel(self.subscription, TODAY, None, TODAY)
        with self.assertRaisesRegex(ValueError, "already cancelled"):
            cancel(self.subscription, TODAY, None, TODAY)

    def test_new_price_applies_from_its_date(self):
        change_price(self.subscription, 12_000, date(2030, 3, 1), TODAY)

        amounts = [cycle.expected_amount_paise for cycle in self.subscription.cycles[:3]]
        self.assertEqual(amounts, [10_000, 10_000, 12_000])
        first, second = self.subscription.prices
        self.assertEqual(first.effective_to, date(2030, 2, 28))
        self.assertEqual(second.reason, PriceChangeReason.hike)

    def test_same_date_corrects_the_price(self):
        change_price(self.subscription, 12_000, date(2030, 3, 1), TODAY)
        change_price(self.subscription, 11_000, date(2030, 3, 1), TODAY)

        self.assertEqual([p.amount_paise for p in self.subscription.prices], [10_000, 11_000])

    def test_price_cannot_start_before_the_newest_one(self):
        change_price(self.subscription, 12_000, date(2030, 3, 1), TODAY)

        with self.assertRaisesRegex(ValueError, "newer price already starts on 2030-03-01"):
            change_price(self.subscription, 9_000, date(2030, 2, 1), TODAY)


if __name__ == "__main__":
    unittest.main()
