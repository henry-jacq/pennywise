"""Runs seed() against Postgres."""

import unittest
from datetime import date

from sqlalchemy import func, select

from app.models import Account, Subscription, SubscriptionPrice
from app.schemas import AccountCreate, SeedData
from app.services.reserve import add_to_reserve, reserve_balance, reserve_history
from app.services.seed import seed
from tests.database import DatabaseTestCase


def example_data(opening_balance: int = 100) -> SeedData:
    return SeedData.model_validate(
        {
            "accounts": [{"name": "Example Bank", "opening_balance": opening_balance}],
            "categories": [{"name": "Entertainment", "kind": "discretionary"}],
            "reserve": {"amount": 500, "date": "2029-12-31", "note": "Savings so far"},
            "subscriptions": [
                {
                    "name": "Magazine",
                    "category": "Entertainment",
                    "account": "Example Bank",
                    "amount": 1200,
                    "coverage_months": 12,
                    "anchor_date": "2030-01-01",
                    "payment_mode": "card",
                }
            ],
        }
    )


class SeedDatabaseTest(DatabaseTestCase):
    def test_adds_each_row_with_one_price(self):
        self.assertEqual(seed(self.session, example_data()), 4)

        price = self.session.scalars(select(SubscriptionPrice)).one()
        subscription = self.session.scalars(select(Subscription)).one()
        self.assertEqual(price.amount_paise, 120_000)
        self.assertEqual(subscription.monthly_accrual_paise(price.effective_from), 10_000)

    def test_second_run_adds_nothing(self):
        seed(self.session, example_data())

        self.assertEqual(seed(self.session, example_data()), 0)
        prices = select(func.count()).select_from(SubscriptionPrice)
        self.assertEqual(self.session.scalar(prices), 1)
        self.assertEqual(reserve_balance(self.session), 50_000)

    def test_existing_row_is_not_overwritten(self):
        seed(self.session, example_data(opening_balance=100))
        seed(self.session, example_data(opening_balance=999))

        self.assertEqual(self.session.scalars(select(Account)).one().opening_balance_paise, 10_000)

    def test_reserve_starts_its_history(self):
        seed(self.session, example_data())

        [step] = reserve_history(self.session)
        self.assertEqual((step.entry.entry_date, step.balance), (date(2029, 12, 31), 50_000))
        self.assertEqual(step.entry.note, "Savings so far")

    def test_reserve_with_a_history_is_not_changed(self):
        add_to_reserve(self.session, 7_000, date(2030, 1, 31), None)

        self.assertEqual(seed(self.session, example_data()), 3)
        self.assertEqual(reserve_balance(self.session), 7_000)

    def test_subscription_can_be_a_regular_investment(self):
        data = example_data()
        data.accounts.append(AccountCreate(name="Fund", type="broker"))
        data.subscriptions[0].category = None
        data.subscriptions[0].investment = "Fund"

        seed(self.session, data)

        subscription = self.session.scalars(select(Subscription)).one()
        self.assertIsNone(subscription.category)
        self.assertEqual(subscription.investment.name, "Fund")
        self.assertEqual(subscription.account.name, "Example Bank")


if __name__ == "__main__":
    unittest.main()
