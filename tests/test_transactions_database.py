"""Runs the transaction service against Postgres."""

import unittest
from datetime import date
from pathlib import Path

from sqlalchemy import select

from app.models import (
    Account,
    AccountType,
    CycleStatus,
    Subscription,
    Transaction,
    TxnDirection,
)
from app.schemas import TransactionCreate
from app.services.billing import next_open_cycle, sync_cycles
from app.services.lookup import find_by_name
from app.services.seed import load_seed_file, seed
from app.services.subscriptions import synced_subscription
from app.services.transactions import (
    build_transaction,
    delete_transaction,
    likely_payments,
    pay_cycle,
    settle_cycle,
    transactions_in,
)
from tests.database import DatabaseTestCase

EXAMPLE_FILE = Path(__file__).parent.parent / "seed.example.toml"
TODAY = date(2026, 1, 28)


class TransactionDatabaseTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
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
            ({"category": "Household"}, "choose the account that pays"),
            ({"to_account": "Example Bank", "account": "Example Bank"}, "two different accounts"),
        ]
        for names, message in cases:
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, message):
                self.build(**names)

    def test_the_only_account_that_can_pay_is_used(self):
        wallet = find_by_name(self.session, Account, "Example Wallet")
        wallet.is_active = False
        self.session.add(Account(name="Fund", type=AccountType.broker))
        self.session.flush()

        transaction = self.save(self.build(category="Household"))

        self.assertEqual(transaction.account.name, "Example Bank")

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

    def test_transfer_is_suggested_for_a_regular_investment(self):
        fund = Account(name="Fund", type=AccountType.broker)
        self.session.add(fund)
        self.music.category, self.music.investment = None, fund
        self.session.flush()
        transfer = self.build(to_account="Fund", account="Example Bank")
        other = self.build(to_account="Example Wallet", account="Example Bank")
        expense = self.build(category="Entertainment", account="Example Bank")

        self.assertEqual(
            likely_payments([self.music], transfer), [next_open_cycle(self.music)]
        )
        for transaction in (other, expense):
            self.assertEqual(likely_payments([self.music], transaction), [])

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
        pay_cycle(self.session, cycle, 9_950, TODAY)
        self.session.flush()

        transaction = self.session.scalars(select(Transaction)).one()
        self.assertEqual(cycle.transaction_id, transaction.id)
        self.assertEqual(transaction.account_id, self.music.account_id)
        self.assertEqual(transaction.amount_paise, 9_950)

    def test_free_period_is_paid_without_a_transaction(self):
        cycle = next_open_cycle(self.music)
        pay_cycle(self.session, cycle, 0, TODAY)
        self.session.flush()

        self.assertEqual(cycle.status, CycleStatus.paid)
        self.assertEqual(self.session.scalars(select(Transaction)).all(), [])

    def test_month_list_is_in_date_order(self):
        for day in (date(2026, 1, 20), date(2026, 1, 5), date(2025, 12, 31)):
            self.save(self.build(day=day, category="Household", account="Example Bank"))

        days = [transaction.txn_date for transaction in transactions_in(self.session, "2026-01")]
        self.assertEqual(days, [date(2026, 1, 5), date(2026, 1, 20)])

    def test_deleting_a_late_payment_restores_the_schedule(self):
        def schedule() -> list[tuple[date, date, date]]:
            return [(c.due_date, c.period_start, c.period_end) for c in self.music.cycles]

        before = schedule()
        cycle = next_open_cycle(self.music)
        pay_cycle(self.session, cycle, 9_950, date(2026, 2, 6))
        self.session.flush()
        self.assertNotEqual(schedule(), before)

        delete_transaction(self.session, cycle.transaction)
        self.session.flush()
        self.session.expire_all()

        self.assertEqual(schedule(), before)
        self.assertEqual(cycle.status, CycleStatus.upcoming)
        self.assertIsNone(cycle.transaction_id)
        self.assertIsNone(cycle.actual_amount_paise)
        self.assertEqual(self.session.scalars(select(Transaction)).all(), [])


class FirstPaymentTest(DatabaseTestCase):
    def test_payment_is_linked_before_its_cycle_is_saved(self):
        seed(self.session, load_seed_file(EXAMPLE_FILE))
        music = synced_subscription(self.session, "Music streaming", date(2026, 2, 1))
        pay_cycle(self.session, next_open_cycle(music), 9_950, date(2026, 2, 1))
        self.session.flush()

        payment = self.session.scalars(select(Transaction)).one()
        self.assertEqual(payment.subscription_id, music.id)


if __name__ == "__main__":
    unittest.main()
