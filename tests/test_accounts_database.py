"""Runs account balances, investments, tags, edits and trends against Postgres."""

import unittest
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import select

from app.models import (
    Account,
    AccountType,
    AllocationPlan,
    ExpenseCategory,
    Goal,
    PlanStatus,
    Transaction,
    Valuation,
)
from app.schemas import TransactionCreate
from app.services.accounts import (
    account_values,
    balances,
    correct_balance,
    holdings,
    record_value,
)
from app.services.editing import change
from app.services.lookup import find_by_name
from app.services.planning import (
    build_plan,
    delete_plan,
    find_plan,
    load_plan_file,
    save_plan,
)
from app.services.reserve import pay_from_reserve
from app.services.seed import load_seed_file, seed
from app.services.tags import add_tags, remove_tags, tag_totals, tagged_transactions
from app.services.transactions import build_transaction
from app.services.trends import MonthTotal, month_totals, spending_by_category
from tests.database import DatabaseTestCase

ROOT = Path(__file__).parent.parent
JANUARY = date(2030, 1, 10)


class MoneyTestCase(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        seed(self.session, load_seed_file(ROOT / "seed.example.toml"))
        self.bank = find_by_name(self.session, Account, "Example Bank")
        self.wallet = find_by_name(self.session, Account, "Example Wallet")

    def add(self, amount: str, day: date = JANUARY, **names: str | int | list[str]) -> Transaction:
        entry = TransactionCreate(amount=amount, date=day, **names)
        transaction = build_transaction(self.session, entry)
        self.session.add(transaction)
        self.session.flush()
        return transaction


class BalanceTest(MoneyTestCase):
    def test_every_movement_counts(self):
        self.add("500", income="Example salary")
        self.add("120.50", category="Household", account="Example Bank")
        expense = self.add("80", category="Household", account="Example Wallet")
        pay_from_reserve(self.session, expense)  # the money still leaves this account
        self.add("300", to_account="Example Wallet", account="Example Bank")

        held = balances(self.session)

        self.assertEqual(held[self.bank.id], 1_000_000 + 50_000 - 12_050 - 30_000)
        self.assertEqual(held[self.wallet.id], 30_000 - 8_000)

    def test_balance_can_be_corrected(self):
        self.add("80", category="Household", account="Example Wallet")
        for balance in (12_345, 0, -500):
            with self.subTest(balance=balance):
                correct_balance(self.session, self.wallet, balance)
                self.session.flush()
                self.assertEqual(balances(self.session)[self.wallet.id], balance)


class InvestmentTest(MoneyTestCase):
    def setUp(self):
        super().setUp()
        self.fund = Account(name="Fund", type=AccountType.broker, opening_balance_paise=100_000)
        self.session.add(self.fund)
        self.session.flush()

    def value(self, value: int, day: date, note: str = "Market moved") -> None:
        record_value(self.session, self.fund, value, day, note)
        self.session.flush()

    def test_without_a_value_it_is_worth_what_was_put_in(self):
        [holding] = holdings(self.session)

        self.assertEqual((holding.value, holding.edits), (100_000, []))

    def test_moved_money_changes_the_value_but_is_not_part_of_an_edit(self):
        self.add("500", to_account="Fund", account="Example Bank")
        self.session.flush()
        self.value(160_000, JANUARY)
        self.add("200", day=date(2030, 1, 11), to_account="Fund", account="Example Bank")
        self.add("50", day=date(2030, 1, 12), to_account="Example Bank", account="Fund")
        self.session.flush()
        self.value(150_000, date(2030, 1, 13), "Market fell")

        [holding] = holdings(self.session)

        self.assertEqual(holding.value, 150_000)
        self.assertEqual(
            [(edit.before, edit.value, edit.note) for edit in holding.edits],
            [(150_000, 160_000, "Market moved"), (175_000, 150_000, "Market fell")],
        )

    def test_same_day_again_replaces_the_value_and_the_note(self):
        self.value(110_000, JANUARY)
        self.value(120_000, JANUARY, "Typing mistake")

        [holding] = holdings(self.session)

        [edit] = holding.edits
        self.assertEqual((holding.value, edit.note), (120_000, "Typing mistake"))

    def test_on_one_day_the_order_of_recording_decides(self):
        self.value(150_000, JANUARY)
        [valuation] = self.session.scalars(select(Valuation))
        earlier = self.add("500", to_account="Fund", account="Example Bank")
        later = self.add("200", to_account="Fund", account="Example Bank")
        earlier.created_at = valuation.updated_at - timedelta(minutes=1)
        later.created_at = valuation.updated_at + timedelta(minutes=1)
        self.session.flush()

        [holding] = holdings(self.session)

        self.assertEqual(holding.value, 150_000 + 20_000)
        self.assertEqual(holding.edits[0].before, 100_000 + 50_000)

    def test_earlier_day_shows_the_value_of_that_day(self):
        self.value(110_000, date(2030, 1, 5))
        self.value(130_000, JANUARY)

        [holding] = holdings(self.session, date(2030, 1, 9))

        self.assertEqual(holding.value, 110_000)

    def test_a_change_needs_a_reason(self):
        with self.assertRaisesRegex(ValueError, "say why"):
            self.value(1, JANUARY, " ")

    def test_account_list_shows_the_value_not_the_money_put_in(self):
        self.value(130_000, JANUARY)

        self.assertEqual(account_values(self.session)[self.fund.id], 130_000)
        self.assertEqual(balances(self.session)[self.fund.id], 100_000)

    def test_value_is_never_changed_without_a_reason(self):
        with self.assertRaisesRegex(ValueError, "invest value"):
            correct_balance(self.session, self.fund, 1)

    def test_only_investments_have_a_value(self):
        with self.assertRaisesRegex(ValueError, "not an investment"):
            record_value(self.session, self.bank, 1, JANUARY, "Test")


class TagTest(MoneyTestCase):
    def test_tags_are_tidied_and_added_up(self):
        first = self.add("100", category="Household", account="Example Bank", tags=["#Goa-Trip"])
        self.add("500", income="Example salary", tags=["goa-trip"])
        self.add("9", category="Household", account="Example Bank")

        [total] = tag_totals(self.session)

        self.assertEqual((total.name, total.count, total.spent), ("goa-trip", 2, 10_000))
        self.assertEqual(tagged_transactions(self.session, "goa-trip")[0], first)
        self.assertEqual(tagged_transactions(self.session, "goa"), [])

    def test_tags_can_be_changed_later(self):
        transaction = self.add("100", category="Household", account="Example Bank")
        add_tags(transaction, ["trip", "food"])
        add_tags(transaction, ["trip"])
        self.session.flush()
        self.session.refresh(transaction)
        self.assertEqual(transaction.tags, ["food", "trip"])

        remove_tags(transaction, ["food"])
        self.session.flush()
        self.session.refresh(transaction)
        self.assertEqual(transaction.tags, ["trip"])
        with self.assertRaisesRegex(ValueError, "has no tag food"):
            remove_tags(transaction, ["food"])


class EditTest(MoneyTestCase):
    def test_only_given_values_change(self):
        goal = change(self.session, Goal, "Rainy day fund", name="Emergency", priority=None)

        self.assertEqual((goal.name, goal.priority), ("Emergency", 100))

    def test_values_that_mean_nothing_or_no_still_count(self):
        goal = change(
            self.session, Goal, "Rainy day fund", monthly_contribution_paise=0, is_active=False
        )

        self.assertEqual((goal.monthly_contribution_paise, goal.is_active), (0, False))

    def test_unusable_names_are_refused(self):
        cases = [("Household", "already exists"), (" ", "1 to 80"), ("x" * 81, "1 to 80")]
        for name, message in cases:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, message):
                change(self.session, ExpenseCategory, "Entertainment", name=name)

    def test_plan_can_be_deleted_until_the_month_is_closed(self):
        plan = build_plan(self.session, load_plan_file(ROOT / "plan.example.yaml"))
        save_plan(self.session, plan)
        delete_plan(self.session, "2030-01")
        self.session.flush()
        self.assertIsNone(find_plan(self.session, "2030-01"))

        self.session.add(
            AllocationPlan(month="2030-02", allocatable_income_paise=0, status=PlanStatus.closed)
        )
        self.session.flush()
        for month, message in (("2030-01", "no saved plan"), ("2030-02", "is closed")):
            with self.subTest(month=month), self.assertRaisesRegex(ValueError, message):
                delete_plan(self.session, month)


class TrendTest(MoneyTestCase):
    def test_months_without_a_plan_are_included(self):
        self.add("500", income="Example salary")
        self.add("90", category="Household", account="Example Bank", spread_months=3)
        self.add("40", day=date(2030, 2, 1), category="Household", account="Example Bank")

        self.assertEqual(
            month_totals(self.session, [], date(2030, 2, 5), 3),
            [
                MonthTotal("2029-12", 0, 0),
                MonthTotal("2030-01", 50_000, 3_000),
                MonthTotal("2030-02", 0, 7_000),
            ],
        )

    def test_most_expensive_category_comes_first(self):
        self.add("10", category="Household", account="Example Bank")
        self.add("40", category="Entertainment", account="Example Bank")

        rows = spending_by_category(self.session, [], "2030-01")

        self.assertEqual(rows, [("Entertainment", 4_000), ("Household", 1_000)])


if __name__ == "__main__":
    unittest.main()
