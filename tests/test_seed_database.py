"""Runs seed() against Postgres. Set TEST_DATABASE_URL to an empty, disposable database."""

import os
import unittest

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema

from app.models import SCHEMA, Account, Base, Subscription, SubscriptionPrice
from app.schemas import SeedData
from app.services.seed import seed

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")


def example_data(opening_balance: int = 100) -> SeedData:
    return SeedData.model_validate(
        {
            "accounts": [{"name": "Example Bank", "opening_balance": opening_balance}],
            "categories": [{"name": "Entertainment", "kind": "discretionary"}],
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


@unittest.skipUnless(TEST_DATABASE_URL, "TEST_DATABASE_URL is not set")
class SeedDatabaseTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine(TEST_DATABASE_URL)
        self.addCleanup(engine.dispose)
        connection = engine.connect()
        self.addCleanup(connection.close)  # closing rolls everything back
        connection.execute(CreateSchema(SCHEMA, if_not_exists=True))
        Base.metadata.create_all(connection)
        self.session = Session(connection)
        self.addCleanup(self.session.close)

    def test_adds_each_row_with_one_price(self):
        self.assertEqual(seed(self.session, example_data()), 3)

        price = self.session.scalars(select(SubscriptionPrice)).one()
        subscription = self.session.scalars(select(Subscription)).one()
        self.assertEqual(price.amount_paise, 120_000)
        self.assertEqual(subscription.monthly_accrual_paise(price.effective_from), 10_000)

    def test_second_run_adds_nothing(self):
        seed(self.session, example_data())

        self.assertEqual(seed(self.session, example_data()), 0)
        prices = select(func.count()).select_from(SubscriptionPrice)
        self.assertEqual(self.session.scalar(prices), 1)

    def test_existing_row_is_not_overwritten(self):
        seed(self.session, example_data(opening_balance=100))
        seed(self.session, example_data(opening_balance=999))

        self.assertEqual(self.session.scalars(select(Account)).one().opening_balance_paise, 10_000)


if __name__ == "__main__":
    unittest.main()
