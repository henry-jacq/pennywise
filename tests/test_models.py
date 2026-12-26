import unittest
from datetime import date
from decimal import Decimal

from app.models import Goal, Subscription, SubscriptionPrice

START = date(2030, 1, 1)


def make_subscription(amount_paise: int, coverage_months: str) -> Subscription:
    return Subscription(
        name="Music streaming",
        coverage_months=Decimal(coverage_months),
        prices=[SubscriptionPrice(amount_paise=amount_paise, effective_from=START)],
    )


def make_goal(current_paise: int = 0, planned_paise: int = 10_000) -> Goal:
    return Goal(
        name="Example goal",
        target_amount_paise=100_000,
        current_amount_paise=current_paise,
        monthly_contribution_paise=planned_paise,
    )


class MonthlyAccrualTest(unittest.TestCase):
    def test_spreads_price_over_coverage(self):
        self.assertEqual(make_subscription(120_000, "12").monthly_accrual_paise(START), 10_000)

    def test_fractional_coverage(self):
        self.assertEqual(make_subscription(10_000, "2.50").monthly_accrual_paise(START), 4_000)

    def test_half_paise_rounds_up(self):
        self.assertEqual(make_subscription(5, "2").monthly_accrual_paise(START), 3)

    def test_annual_cost_is_not_twelve_rounded_months(self):
        subscription = make_subscription(100_000, "3")
        self.assertEqual(subscription.monthly_accrual_paise(START), 33_333)
        self.assertEqual(subscription.annual_cost_paise(START), 400_000)

    def test_large_price_stays_exact(self):
        price = 2**53 + 1
        self.assertEqual(make_subscription(price, "1").monthly_accrual_paise(START), price)

    def test_no_price_in_force_costs_nothing(self):
        subscription = make_subscription(10_000, "1")
        self.assertEqual(subscription.monthly_accrual_paise(date(2029, 12, 31)), 0)


class MonthsToTargetTest(unittest.TestCase):
    def test_uses_planned_pace_when_none_observed(self):
        self.assertEqual(make_goal().months_to_target(), 10)

    def test_observed_pace_wins_and_rounds_up(self):
        self.assertEqual(make_goal().months_to_target(30_000), 4)

    def test_stalled_goal_has_no_eta(self):
        self.assertIsNone(make_goal().months_to_target(0))

    def test_no_planned_pace_has_no_eta(self):
        self.assertIsNone(make_goal(planned_paise=0).months_to_target())

    def test_reached_goal_needs_no_months(self):
        self.assertEqual(make_goal(current_paise=100_000).months_to_target(), 0)

    def test_reached_goal_needs_no_months_when_stalled(self):
        self.assertEqual(make_goal(current_paise=100_000).months_to_target(0), 0)


if __name__ == "__main__":
    unittest.main()
