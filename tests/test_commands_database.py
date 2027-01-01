"""Runs commands for the reserve and regular investments against Postgres."""

import os
import unittest
from datetime import date
from unittest.mock import patch

from click.testing import Result
from sqlalchemy import select
from typer.testing import CliRunner

# Set before importing main, so these tests can never reach a real database.
os.environ["DATABASE_URL"] = "postgresql+psycopg://nobody@127.0.0.1:1/unused"

from app.core.db import SessionLocal
from app.core.months import month_of
from app.models import (
    Account,
    AccountType,
    AllocationPlan,
    CategoryKind,
    ExpenseCategory,
    Goal,
    GoalContribution,
    GoalKind,
    PlanStatus,
    ReserveEntry,
    Transaction,
)
from app.services.accounts import find_holding
from app.services.billing import add_months
from app.services.reserve import reserve_balance
from main import cli
from tests.database import DatabaseTestCase

TODAY = date.today()


class CommandTestCase(DatabaseTestCase):
    """A bank, an investment, a category, an emergency fund and 5,000 in the reserve."""

    def setUp(self):
        super().setUp()
        self.fund = Account(name="Fund", type=AccountType.broker)
        self.rainy_day = Goal(
            name="Rainy day",
            kind=GoalKind.emergency_fund,
            target_amount_paise=1_000_000,
            current_amount_paise=400_000,
        )
        self.shares = Goal(
            name="Shares", kind=GoalKind.investment, target_amount_paise=1_000_000
        )
        self.session.add_all(
            [
                Account(name="Bank", opening_balance_paise=10_000_000),
                ExpenseCategory(name="Household", kind=CategoryKind.essential),
                self.fund,
                self.rainy_day,
                self.shares,
                ReserveEntry(entry_date=TODAY, amount_paise=500_000, note="Savings so far"),
            ]
        )
        self.session.flush()

        # Commands use this test's connection, so nothing is really saved or shared.
        connection = {
            "bind": self.session.connection(),
            "join_transaction_mode": "create_savepoint",
        }
        self.enterContext(patch.dict(SessionLocal.kw, connection))
        self.enterContext(patch.dict(os.environ, {"SYNC_FOLDER": ""}))

    def invoke(self, *arguments: str, answer: str = "y\n") -> Result:
        result = CliRunner().invoke(cli, list(arguments), input=answer)
        self.session.expire_all()
        return result

    def run_command(self, *arguments: str, answer: str = "y\n") -> str:
        result = self.invoke(*arguments, answer=answer)
        self.assertEqual(result.exit_code, 0, result.output)
        return result.output

    def assert_refused(self, message: str, *arguments: str) -> str:
        result = self.invoke(*arguments)
        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn(message, result.output)
        return result.output

    def close(self, month: str) -> None:
        self.session.add(
            AllocationPlan(month=month, allocatable_income_paise=0, status=PlanStatus.closed)
        )
        self.session.flush()

    def invested(self) -> int:
        return find_holding(self.session, self.fund).value

    def transactions(self) -> list[Transaction]:
        return list(self.session.scalars(select(Transaction).order_by(Transaction.id)))


class ReserveTest(CommandTestCase):
    def held(self) -> int:
        return reserve_balance(self.session)

    def test_show_says_what_to_do_next(self):
        self.assertIn('--goal "Rainy day"', self.run_command("reserve", "show"))

        self.run_command("reserve", "set", "0", "--note", "Spent")
        output = self.run_command("reserve", "show")
        self.assertIn("The reserve holds ₹0.00.", output)
        self.assertIn("pennywise close", output)

    def test_show_explains_a_reserve_below_zero(self):
        self.session.add(ReserveEntry(entry_date=TODAY, amount_paise=-600_000, month="2030-01"))
        self.session.flush()

        output = self.run_command("reserve", "show")

        self.assertIn("₹1,000.00 below zero", output)
        self.assertNotIn("reserve give", output)

    def test_history_shows_every_change_with_its_reason(self):
        self.run_command(
            *("tx", "add", "800", "--category", "Household", "--account", "Bank"),
            *("--from-reserve", "--note", "Plumber"),
        )
        self.run_command("reserve", "give", "1000", "--goal", "Rainy day", "--note", "First this")
        self.run_command("reserve", "set", "3000", "--note", "Counted it")

        lines = self.run_command("reserve", "history").splitlines()
        self.assertEqual(
            [line.split()[2:] for line in lines[1::2]],
            [
                ["+₹5,000.00", "₹5,000.00", "entered", "by", "hand"],
                ["-₹800.00", "₹4,200.00", "Household"],
                ["-₹1,000.00", "₹3,200.00", "to", "Rainy", "day"],
                ["-₹200.00", "₹3,000.00", "entered", "by", "hand"],
            ],
        )
        notes = [line.strip() for line in lines[2::2]]
        self.assertEqual(notes, ["Savings so far", "Plumber", "First this", "Counted it"])

    def test_empty_history_says_how_it_grows(self):
        self.session.delete(self.session.scalars(select(ReserveEntry)).one())
        self.session.flush()

        self.assertIn("Nothing yet", self.run_command("reserve", "history"))

    def test_investing_moves_money_and_can_be_undone(self):
        give = ("reserve", "give", "1000", "--invest", "Fund")
        self.assert_refused("which account it leaves", *give)
        self.assertIn("holds ₹4,000.00", self.run_command(*give, "--account", "Bank"))
        self.assertEqual(self.invested(), 100_000)

        [transfer] = self.transactions()
        number = str(transfer.reserve_entry.id)
        output = self.assert_refused(f"reserve undo {number}", "tx", "delete", str(transfer.id))
        self.assertNotIn("Delete it?", output)
        self.assertIn("holds ₹5,000.00", self.run_command("reserve", "undo", number))
        self.assertEqual((self.invested(), self.held()), (0, 500_000))

    def test_expense_is_put_back_by_deleting_it(self):
        self.run_command(
            *("tx", "add", "800", "--category", "Household", "--account", "Bank", "--from-reserve")
        )
        [expense] = self.transactions()

        number = str(expense.reserve_entry.id)
        self.assert_refused(f"pennywise tx delete {expense.id}", "reserve", "undo", number)
        self.run_command("tx", "delete", str(expense.id))
        self.assertEqual(self.held(), 500_000)

    def test_what_makes_no_sense_is_refused(self):
        cases = [
            ("holds ₹5,000.00, which is not enough", "give", "5000.01", "--goal", "Rainy day"),
            ("'Nope' not found", "give", "1", "--goal", "Nope"),
            ("Bank is not an investment", "give", "1", "--invest", "Bank", "--account", "Fund"),
            ("no entry 0", "undo", "0"),
            ("say why", "set", "1", "--note", " "),
            ("already holds", "set", "5000", "--note", "Same"),
        ]
        for message, *arguments in cases:
            with self.subTest(arguments=arguments):
                self.assert_refused(message, "reserve", *arguments)
        self.assertEqual(self.held(), 500_000)
