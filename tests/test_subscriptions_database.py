"""Runs the adding and paying of subscriptions against Postgres."""

import unittest
from datetime import date
from decimal import Decimal

from app.models import (
    Account,
    AccountType,
    CategoryKind,
    CycleStatus,
    ExpenseCategory,
    PaymentMode,
    Subscription,
)
from app.schemas import SubscriptionCreate
from app.services.billing import next_open_cycle
from app.services.subscriptions import (
    add_subscription,
    cancel,
    change_price,
    only_paying_account,
    resume,
    synced_subscription,
)
from app.services.transactions import pay_cycle
from tests.database import DatabaseTestCase

TODAY = date(2030, 1, 15)


class AddSubscriptionTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.bank = Account(name="Bank")
        self.fund = Account(name="Fund", type=AccountType.broker)
        self.fitness = ExpenseCategory(name="Fitness", kind=CategoryKind.discretionary)
        self.session.add_all([self.bank, self.fund, self.fitness])
        self.session.flush()

    def add(self, first: date = TODAY, every: int = 1, **names: str) -> Subscription:
        names = names or {"category": "Fitness"}
        entry = SubscriptionCreate(
            **({"name": "Gym", "account": "Bank"} | names),
            amount=900,
            billing_interval_count=every,
            coverage_months=every,
            anchor_date=first,
            payment_mode=PaymentMode.auto_debit,
        )
        subscription = add_subscription(self.session, entry, TODAY)
        self.session.flush()
        return subscription

    def open_dates(self, today: date = TODAY) -> list[date]:
        """Read back the way every command does."""
        self.session.expire_all()
        gym = synced_subscription(self.session, "Gym", today)
        return [c.due_date for c in gym.cycles if c.status == CycleStatus.upcoming]

    def test_first_payment_is_not_paid_yet(self):
        cases = [
            (date(2030, 1, 5), date(2030, 2, 5)),
            (TODAY, date(2030, 2, 15)),
            (date(2030, 3, 1), date(2030, 4, 1)),
        ]
        for first, second in cases:
            with self.subTest(first=first):
                gym = self.add(first)
                self.assertEqual(self.open_dates()[:2], [first, second])
                self.assertNotIn(CycleStatus.paid, [cycle.status for cycle in gym.cycles])
                self.session.delete(gym)

    def test_payments_missed_since_the_first_one_are_owed(self):
        self.add(date(2029, 10, 31))

        self.assertEqual(
            self.open_dates()[:4],
            [date(2029, 10, 31), date(2029, 11, 30), date(2029, 12, 31), date(2030, 1, 31)],
        )

    def test_a_payment_covers_the_months_until_the_next(self):
        gym = self.add(every=3)

        self.assertEqual(gym.coverage_months, Decimal(3))
        self.assertEqual(gym.monthly_accrual_paise(TODAY), 30_000)
        self.assertEqual(self.open_dates()[:2], [TODAY, date(2030, 4, 15)])

    def test_cost_is_known_before_the_first_payment(self):
        gym = self.add(date(2030, 3, 1))

        self.assertEqual(gym.monthly_accrual_paise(TODAY), 90_000)
        change_price(gym, 80_000, TODAY, TODAY)
        self.assertEqual(next_open_cycle(gym).expected_amount_paise, 80_000)

    def test_paying_the_first_one_keeps_the_schedule(self):
        self.add()
        gym = synced_subscription(self.session, "Gym", TODAY)
        pay_cycle(self.session, next_open_cycle(gym), 90_000, TODAY)
        self.session.flush()

        self.assertEqual(self.open_dates()[0], date(2030, 2, 15))

    def test_wrong_first_date_can_be_corrected(self):
        gym = self.add(date(2029, 10, 31))
        cancel(gym, date(2029, 10, 31), None, TODAY)
        self.session.flush()
        resume(gym, date(2030, 1, 31), TODAY)
        self.session.flush()

        self.assertEqual(self.open_dates()[:2], [date(2030, 1, 31), date(2030, 2, 28)])

    def test_first_payment_must_be_near(self):
        for allowed in (date(2029, 1, 15), date(2031, 7, 14)):
            with self.subTest(allowed=allowed):
                self.session.delete(self.add(allowed))
        for refused in (date(2029, 1, 14), date(2031, 7, 15)):
            message = "on or after 2029-01-15, and before 2031-07-15"
            with self.subTest(refused=refused), self.assertRaisesRegex(ValueError, message):
                self.add(refused)

    def test_money_goes_to_a_category_or_an_investment(self):
        gym = self.add()
        sip = self.add(name="SIP", investment="Fund")

        self.assertEqual((gym.category, gym.investment), (self.fitness, None))
        self.assertEqual((sip.category, sip.investment, sip.account), (None, self.fund, self.bank))

    def test_wrong_names_are_refused(self):
        self.add()
        cases = [
            ({"category": "Fitness"}, "'Gym' already exists"),
            ({"name": "New", "category": "Nope"}, "'Nope' not found. Known: Fitness"),
            ({"name": "New", "investment": "Nope"}, "'Nope' not found"),
            ({"name": "New", "investment": "Fund", "account": "Nope"}, "'Nope' not found"),
            ({"name": "New", "investment": "Bank", "account": "Fund"}, "Bank is not an investment"),
            ({"name": "New", "investment": "Fund", "account": "Fund"}, "the investment itself"),
        ]
        for names, message in cases:
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, message):
                self.add(**names)

    def test_only_account_that_can_pay_is_used(self):
        closed = Account(name="Closed", is_active=False)
        self.session.add(closed)
        self.session.flush()
        self.assertEqual(only_paying_account(self.session), self.bank)

        closed.is_active = True
        with self.assertRaisesRegex(ValueError, "--account. Known: Bank, Closed"):
            only_paying_account(self.session)

        self.bank.is_active = closed.is_active = False
        with self.assertRaisesRegex(ValueError, "Known: none"):
            only_paying_account(self.session)


if __name__ == "__main__":
    unittest.main()
