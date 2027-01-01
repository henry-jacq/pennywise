import unittest
from datetime import date
from decimal import Decimal

from app.models import (
    BillingIntervalUnit,
    CycleStatus,
    Subscription,
    SubscriptionPrice,
    SubscriptionStatus,
)
from app.services.billing import (
    add_months,
    cash_by_month,
    cost_by_month,
    mark_paid,
    next_open_cycle,
    spread_cost,
    sync_cycles,
)

TODAY = date(2030, 1, 15)


def make_subscription(
    anchor: date = date(2030, 1, 10),
    every: int = 1,
    unit: BillingIntervalUnit = BillingIntervalUnit.month,
    coverage: str = "1",
    amount_paise: int = 10_000,
) -> Subscription:
    return Subscription(
        name="Magazine",
        anchor_date=anchor,
        billing_interval_count=every,
        billing_interval_unit=unit,
        coverage_months=Decimal(coverage),
        status=SubscriptionStatus.active,
        prices=[SubscriptionPrice(amount_paise=amount_paise, effective_from=anchor)],
    )


def due_dates(subscription: Subscription) -> list[date]:
    return [cycle.due_date for cycle in subscription.cycles]


class AddMonthsTest(unittest.TestCase):
    def test_crosses_years(self):
        self.assertEqual(add_months(date(2030, 11, 5), 3), date(2031, 2, 5))

    def test_short_month_uses_its_last_day(self):
        self.assertEqual(add_months(date(2032, 1, 31), 1), date(2032, 2, 29))


class SyncCyclesTest(unittest.TestCase):
    def test_plans_eighteen_months_from_last_payment(self):
        subscription = make_subscription(every=3)
        sync_cycles(subscription, TODAY)

        first, second = subscription.cycles[:2]
        self.assertEqual(first.status, CycleStatus.paid)
        self.assertEqual(first.actual_amount_paise, 10_000)
        self.assertEqual(second.status, CycleStatus.upcoming)
        self.assertEqual((first.period_start, first.period_end), (date(2030, 1, 10), date(2030, 4, 9)))
        self.assertEqual(due_dates(subscription)[-1], date(2031, 7, 10))
        self.assertEqual([c.cycle_index for c in subscription.cycles], [1, 2, 3, 4, 5, 6, 7])

    def test_month_end_does_not_drift(self):
        subscription = make_subscription(anchor=date(2030, 1, 31))
        sync_cycles(subscription, date(2030, 1, 31))

        self.assertEqual(
            due_dates(subscription)[:3], [date(2030, 1, 31), date(2030, 2, 28), date(2030, 3, 31)]
        )

    def test_day_week_and_year_intervals(self):
        cases = [
            (28, BillingIntervalUnit.day, date(2030, 2, 7)),
            (2, BillingIntervalUnit.week, date(2030, 1, 24)),
            (1, BillingIntervalUnit.year, date(2031, 1, 10)),
        ]
        for every, unit, second_due in cases:
            with self.subTest(unit=unit):
                subscription = make_subscription(every=every, unit=unit)
                sync_cycles(subscription, TODAY)
                self.assertEqual(due_dates(subscription)[1], second_due)

    def test_second_run_keeps_the_same_cycles(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        before = list(subscription.cycles)
        sync_cycles(subscription, TODAY)

        self.assertEqual(subscription.cycles, before)

    def test_missed_payment_stays_open(self):
        subscription = make_subscription(anchor=date(2029, 11, 10))
        sync_cycles(subscription, TODAY)
        sync_cycles(subscription, TODAY)

        statuses = [cycle.status for cycle in subscription.cycles[:3]]
        self.assertEqual(statuses, [CycleStatus.paid, CycleStatus.upcoming, CycleStatus.upcoming])
        self.assertEqual(due_dates(subscription)[1], date(2029, 12, 10))

    def test_price_change_applies_by_due_date_but_not_to_paid_cycles(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        subscription.prices[0].effective_to = date(2030, 1, 9)
        subscription.prices.append(
            SubscriptionPrice(amount_paise=12_000, effective_from=date(2030, 1, 10), effective_to=date(2030, 2, 28))
        )
        subscription.prices.append(
            SubscriptionPrice(amount_paise=15_000, effective_from=date(2030, 3, 1))
        )
        sync_cycles(subscription, TODAY)

        amounts = [cycle.expected_amount_paise for cycle in subscription.cycles[:3]]
        self.assertEqual(amounts, [10_000, 12_000, 15_000])

    def test_cadence_change_replans_open_cycles_only(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        subscription.billing_interval_count = 6
        sync_cycles(subscription, TODAY)

        self.assertEqual(
            due_dates(subscription),
            [date(2030, 1, 10), date(2030, 7, 10), date(2031, 1, 10), date(2031, 7, 10)],
        )

    def test_payment_made_early_is_not_planned_again(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        subscription.cycles[1].status = CycleStatus.paid
        before = due_dates(subscription)
        sync_cycles(subscription, TODAY)

        self.assertEqual(due_dates(subscription), before)

    def test_later_cycle_paid_first_keeps_the_earlier_one(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        subscription.cycles[2].status = CycleStatus.paid
        before = [(c.cycle_index, c.due_date) for c in subscription.cycles]
        sync_cycles(subscription, TODAY)

        self.assertEqual([(c.cycle_index, c.due_date) for c in subscription.cycles], before)

    def test_cancelled_stops_at_the_cancel_date(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        subscription.status = SubscriptionStatus.cancelled
        subscription.cancelled_at = date(2030, 3, 10)
        sync_cycles(subscription, TODAY)

        self.assertEqual(due_dates(subscription), [date(2030, 1, 10), date(2030, 2, 10)])

    def test_cancellation_recorded_late_drops_unpaid_cycles_after_it(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        subscription.status = SubscriptionStatus.cancelled
        subscription.cancelled_at = date(2030, 2, 1)
        sync_cycles(subscription, date(2030, 4, 15))

        self.assertEqual(due_dates(subscription), [date(2030, 1, 10)])

    def test_loaded_as_stopped_owes_nothing(self):
        stopped = (
            SubscriptionStatus.paused,
            SubscriptionStatus.lapsed,
            SubscriptionStatus.cancelled,
        )
        for status in stopped:
            with self.subTest(status=status):
                subscription = make_subscription()
                subscription.status = status
                for today in (date(2030, 6, 1), date(2030, 9, 1)):
                    sync_cycles(subscription, today)
                    self.assertEqual([c.status for c in subscription.cycles], [CycleStatus.paid])

    def test_pause_leaves_a_gap(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        subscription.status = SubscriptionStatus.paused
        sync_cycles(subscription, TODAY)
        self.assertEqual(due_dates(subscription), [date(2030, 1, 10)])

        subscription.status = SubscriptionStatus.active
        sync_cycles(subscription, date(2030, 4, 15))
        self.assertEqual(due_dates(subscription)[:2], [date(2030, 1, 10), date(2030, 5, 10)])
        self.assertEqual(subscription.cycles[1].cycle_index, 2)

    def test_resuming_with_a_new_payment_date_starts_there(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        subscription.status = SubscriptionStatus.paused
        sync_cycles(subscription, TODAY)
        subscription.status = SubscriptionStatus.active
        subscription.anchor_date = date(2030, 4, 12)
        sync_cycles(subscription, date(2030, 4, 15))

        self.assertEqual(due_dates(subscription)[1:3], [date(2030, 4, 12), date(2030, 5, 12)])
        self.assertEqual(subscription.cycles[1].status, CycleStatus.paid)

    def test_missing_price_is_reported(self):
        subscription = make_subscription()
        subscription.prices[0].effective_to = date(2030, 2, 1)

        with self.assertRaisesRegex(ValueError, "Magazine has no price for 2030-02-10"):
            sync_cycles(subscription, TODAY)


class PaymentTest(unittest.TestCase):
    def test_oldest_unpaid_cycle_comes_first(self):
        subscription = make_subscription(anchor=date(2029, 11, 10))
        sync_cycles(subscription, TODAY)

        self.assertEqual(next_open_cycle(subscription).due_date, date(2029, 12, 10))

    def test_nothing_open_after_cancelling(self):
        subscription = make_subscription()
        subscription.status = SubscriptionStatus.cancelled
        sync_cycles(subscription, TODAY)

        self.assertIsNone(next_open_cycle(subscription))

    def test_paid_cycle_survives_replanning_and_counts_the_actual_amount(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        mark_paid(next_open_cycle(subscription), 12_000, TODAY)
        sync_cycles(subscription, TODAY)

        self.assertEqual(subscription.cycles[1].status, CycleStatus.paid)
        self.assertEqual(subscription.cycles[1].paid_on, TODAY)
        self.assertEqual(cash_by_month([subscription], 2030)[0], 10_000 + 12_000)
        self.assertEqual(next_open_cycle(subscription).due_date, date(2030, 3, 10))

    def test_late_payment_restarts_the_schedule(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        late = date(2030, 2, 14)
        sync_cycles(subscription, late)
        paid = next_open_cycle(subscription)
        mark_paid(paid, 10_000, late)
        sync_cycles(subscription, late)

        self.assertEqual((paid.due_date, paid.period_start), (date(2030, 2, 10), late))
        self.assertEqual(paid.period_end, date(2030, 3, 13))
        self.assertEqual(due_dates(subscription)[2:4], [date(2030, 3, 14), date(2030, 4, 14)])

    def test_late_payment_recorded_later_moves_overdue_cycles_too(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        today = date(2030, 4, 20)
        sync_cycles(subscription, today)
        mark_paid(next_open_cycle(subscription), 10_000, date(2030, 2, 14))
        sync_cycles(subscription, today)

        self.assertEqual(
            due_dates(subscription)[2:5], [date(2030, 3, 14), date(2030, 4, 14), date(2030, 5, 14)]
        )
        self.assertEqual(next_open_cycle(subscription).due_date, date(2030, 3, 14))

    def test_early_and_on_time_payments_keep_the_schedule(self):
        for paid_on in (date(2030, 2, 8), date(2030, 2, 10)):
            with self.subTest(paid_on=paid_on):
                subscription = make_subscription()
                sync_cycles(subscription, TODAY)
                before = due_dates(subscription)
                mark_paid(next_open_cycle(subscription), 10_000, paid_on)
                sync_cycles(subscription, TODAY)
                self.assertEqual(due_dates(subscription), before)

    def test_old_payment_does_not_move_a_schedule_that_was_paid_since(self):
        subscription = make_subscription()
        sync_cycles(subscription, TODAY)
        mark_paid(subscription.cycles[2], 10_000, date(2030, 3, 10))
        before = due_dates(subscription)
        mark_paid(subscription.cycles[1], 10_000, date(2030, 3, 12))

        self.assertEqual(due_dates(subscription), before)

    def test_cash_counts_in_the_month_it_was_paid(self):
        subscription = make_subscription(every=6)
        sync_cycles(subscription, TODAY)
        mark_paid(next_open_cycle(subscription), 10_000, date(2030, 8, 2))

        cash = cash_by_month([subscription], 2030)
        self.assertEqual((cash[6], cash[7]), (0, 10_000))


class SpreadCostTest(unittest.TestCase):
    def test_shares_add_up(self):
        cases = [
            (10_000, "3", [3334, 3333, 3333]),
            (10_000, "2.5", [4000, 4000, 2000]),
            (10_000, "0.92", [10_000]),
            (1, "1.5", [0, 1]),
        ]
        for amount, coverage, shares in cases:
            with self.subTest(coverage=coverage):
                self.assertEqual(spread_cost(amount, Decimal(coverage)), shares)
                self.assertEqual(sum(shares), amount)


class YearTotalsTest(unittest.TestCase):
    def setUp(self):
        self.quarterly = make_subscription(
            anchor=date(2029, 12, 10), every=3, coverage="3", amount_paise=30_000
        )
        sync_cycles(self.quarterly, TODAY)

    def test_cash_lands_in_the_payment_month(self):
        cash = cash_by_month([self.quarterly], 2030)

        self.assertEqual(cash, [0, 0, 30_000, 0, 0, 30_000, 0, 0, 30_000, 0, 0, 30_000])

    def test_cost_is_level_and_includes_last_years_payment(self):
        self.assertEqual(cost_by_month([self.quarterly], 2030), [10_000] * 12)

    def test_skipped_cycle_costs_nothing(self):
        self.quarterly.cycles[1].status = CycleStatus.skipped

        self.assertEqual(cash_by_month([self.quarterly], 2030)[2], 0)

    def test_investing_takes_cash_but_costs_nothing(self):
        self.quarterly.investment_id = 1

        self.assertEqual(sum(cash_by_month([self.quarterly], 2030)), 4 * 30_000)
        self.assertEqual(cost_by_month([self.quarterly], 2030), [0] * 12)

    def test_no_subscriptions(self):
        self.assertEqual(cash_by_month([], 2030), [0] * 12)


if __name__ == "__main__":
    unittest.main()
