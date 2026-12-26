"""Runs the transaction service against Postgres. Set TEST_DATABASE_URL to a disposable database."""

import os
import unittest
from datetime import date
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema

from app.models import SCHEMA, Account, Base, CycleStatus, Subscription, Transaction, TxnDirection
from app.schemas import TransactionCreate
from app.services.billing import next_open_cycle, sync_cycles
from app.services.seed import load_seed_file, seed
from app.services.transactions import build_transaction, likely_payments, pay_cycle, settle_cycle

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
EXAMPLE_FILE = Path(__file__).parent.parent / "seed.example.toml"
TODAY = date(2026, 1, 28)


@unittest.skipUnless(TEST_DATABASE_URL, "TEST_DATABASE_URL is not set")
class TransactionDatabaseTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine(TEST_DATABASE_URL)
        self.addCleanup(engine.dispose)
        connection = engine.connect()
        self.addCleanup(connection.close)  # closing rolls everything back
        connection.execute(CreateSchema(SCHEMA, if_not_exists=True))
        Base.metadata.create_all(connection)
        self.session = Session(connection)
        self.addCleanup(self.session.close)
        seed(self.session, load_seed_file(EXAMPLE_FILE))
        self.subscriptions = list(self.session.scalars(select(Subscription)))
        for subscription in self.subscriptions:
            sync_cycles(subscription, TODAY)
        self.session.flush()
        self.music = next(s for s in self.subscriptions if s.name == "Music streaming")

    def build(self, amount: str = "100", day: date = TODAY, **names: str) -> Transaction:
        entry = TransactionCreate(amount=amount, date=day, **names)
        return build_transaction(self.session, entry)

    def save(self, transaction: Transaction) -> Transaction:
        self.session.add(transaction)
        self.session.flush()
        return transaction

    def test_target_decides_the_direction(self):
        cases = [
            ({"category": "Household", "account": "Example Bank"}, TxnDirection.outflow),
            ({"envelope": "Repairs", "account": "Example Bank"}, TxnDirection.outflow),
            ({"income": "Example salary"}, TxnDirection.inflow),
            ({"to_account": "Example Wallet", "account": "Example Bank"}, TxnDirection.transfer),
        ]
        bank = self.session.scalars(select(Account).where(Account.name == "Example Bank")).one()
        for names, direction in cases:
            with self.subTest(names=names):
                transaction = self.save(self.build(**names))
                self.assertEqual(transaction.direction, direction)
                self.assertEqual(transaction.account_id, bank.id)

    def test_unclear_names_are_rejected(self):
        cases = [
            ({"category": "Nope", "account": "Example Bank"}, "'Nope' not found"),
            ({"category": "Household"}, "choose an account"),
            ({"to_account": "Example Bank", "account": "Example Bank"}, "two different accounts"),
        ]
        for names, message in cases:
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, message):
                self.build(**names)

    def test_nearby_payment_is_suggested_and_settled(self):
        transaction = self.build(category="Entertainment", account="Example Bank")

        (cycle,) = likely_payments(self.subscriptions, transaction)
        self.assertEqual(cycle.due_date, date(2026, 2, 1))
        settle_cycle(cycle, transaction)
        self.save(transaction)

        self.assertEqual(cycle.status, CycleStatus.paid)
        self.assertEqual(cycle.actual_amount_paise, 10_000)
        self.assertEqual(cycle.transaction_id, transaction.id)
        self.assertEqual(transaction.subscription_id, self.music.id)

    def test_distant_or_unrelated_payment_is_not_suggested(self):
        early = self.build(day=date(2026, 1, 20), category="Entertainment", account="Example Bank")
        other = self.build(category="Household", account="Example Bank")

        self.assertEqual(likely_payments(self.subscriptions, early), [])
        self.assertEqual(likely_payments(self.subscriptions, other), [])

    def test_payment_already_marked_is_linked_not_paid_again(self):
        first = self.music.cycles[0]
        transaction = self.build(
            "99.50", first.paid_on, category="Entertainment", account="Example Wallet"
        )

        self.assertEqual(likely_payments(self.subscriptions, transaction), [first])
        settle_cycle(first, transaction)
        self.save(transaction)

        self.assertEqual(first.transaction_id, transaction.id)
        self.assertEqual(next_open_cycle(self.music).due_date, date(2026, 2, 1))
        self.assertEqual(likely_payments(self.subscriptions, transaction), [])

    def test_paying_a_subscription_records_one_transaction(self):
        cycle = next_open_cycle(self.music)
        pay_cycle(cycle, 9_950, TODAY)
        self.session.flush()

        transaction = self.session.scalars(select(Transaction)).one()
        self.assertEqual(cycle.transaction_id, transaction.id)
        self.assertEqual(transaction.account_id, self.music.account_id)
        self.assertEqual(transaction.amount_paise, 9_950)

    def test_free_period_is_paid_without_a_transaction(self):
        cycle = next_open_cycle(self.music)
        pay_cycle(cycle, 0, TODAY)
        self.session.flush()

        self.assertEqual(cycle.status, CycleStatus.paid)
        self.assertEqual(self.session.scalars(select(Transaction)).all(), [])


if __name__ == "__main__":
    unittest.main()
