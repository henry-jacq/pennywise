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


class InvestAddTest(CommandTestCase):
    def test_new_investment_can_be_used_at_once(self):
        output = self.run_command("invest", "add", " Gold ", "--note", "Safe")

        for command in ("reserve give", "tx add", "subs add", "invest value"):
            self.assertIn(f"pennywise {command}", output)
        gold = self.session.scalars(select(Account).where(Account.name == "Gold")).one()
        self.assertEqual((gold.type, gold.notes), (AccountType.broker, "Safe"))
        self.run_command("reserve", "give", "500", "--invest", "Gold", "--account", "Bank")
        self.assertIn("₹500.00", self.run_command("invest", "list"))

    def test_existing_name_is_refused(self):
        for name in ("Fund", "Bank"):
            with self.subTest(name=name):
                self.assert_refused(f"'{name}' already exists", "invest", "add", name)

    def test_empty_list_says_how_to_start(self):
        self.fund.is_active = False
        self.session.flush()

        self.assertIn("pennywise invest add", self.run_command("invest", "list"))


class RegularInvestmentTest(CommandTestCase):
    def setUp(self):
        super().setUp()
        self.added = self.run_command("subs", "add", "Fund SIP", "2000", "--invest", "Fund")

    def test_added_with_what_to_do_next(self):
        self.assertIn(f"first payment of ₹2,000.00 is due on {TODAY}", self.added)
        self.assertIn('pennywise subs pay "Fund SIP"', self.added)
        self.assertIn("moves the money to Fund", self.added)
        self.assertNotIn("Unpaid so far", self.added)
        self.assert_refused(
            "already exists", "subs", "add", "Fund SIP", "2000", "--invest", "Fund"
        )

    def test_payments_missed_so_far_are_listed(self):
        first = add_months(TODAY, -1)
        start = ("subs", "add", "Gym", "900", "--category", "Household", "--first", str(first))

        # On the last day of a month, the payment after it can be overdue as well.
        self.assertIn(f"Unpaid so far: {first}", self.run_command(*start))

    def test_first_payment_is_not_in_a_closed_month(self):
        first = add_months(TODAY, -1)
        self.close(month_of(first))

        self.assert_refused(
            f"{month_of(first)} is closed",
            *("subs", "add", "Gym", "900", "--category", "Household", "--first", str(first)),
        )

    def test_payment_for_a_closed_month_is_refused(self):
        due = add_months(TODAY, 1)
        self.run_command(
            *("subs", "add", "Gym", "900", "--category", "Household", "--first", str(due))
        )
        self.close(month_of(due))

        self.assert_refused(f"{month_of(due)} is closed", "subs", "pay", "Gym")
        self.assertEqual(self.transactions(), [])

    def test_a_cost_is_not_said_to_move_money(self):
        output = self.run_command("subs", "add", "Gym", "900", "--category", "Household")

        self.assertNotIn("moves the money", output)

    def test_it_is_not_in_the_costs(self):
        self.run_command("subs", "add", "Gym", "900", "--category", "Household", "--every", "3")

        costs, invested = self.run_command("subs", "list").split("Invested each month")
        self.assertNotIn("Fund SIP", costs)
        self.assertEqual(costs.split()[-1], "₹300.00")
        self.assertIn("Fund SIP", invested)
        self.assertEqual(invested.split()[-1], "₹2,000.00")

        review = self.run_command("subs", "review")
        self.assertNotIn("Fund SIP", review)
        self.assertEqual(review.split()[-1], "₹3,600.00")
        self.assertNotIn("₹2,", self.run_command("subs", "accrual", str(TODAY.year)))

    def test_its_payments_are_announced(self):
        for command in ("upcoming", "alerts"):
            with self.subTest(command=command):
                self.assertIn("Fund SIP", self.run_command("subs", command))
        self.assertIn("₹2,000.00", self.run_command("subs", "calendar", str(TODAY.year)))

    def test_list_without_investments_has_no_part_for_them(self):
        self.run_command("subs", "cancel", "Fund SIP")

        self.assertNotIn("Invested", self.run_command("subs", "list"))

    def test_paying_moves_the_money(self):
        output = self.run_command("subs", "pay", "Fund SIP")

        self.assertIn("₹2,000.00 moved to Fund.", output)
        self.assertNotIn("your goal", output)
        self.assertEqual(self.invested(), 200_000)
        self.assertIn("Fund SIP to Fund", self.run_command("tx", "list"))

        [payment] = self.transactions()
        self.assertEqual(self.invoke("tx", "delete", str(payment.id), answer="n\n").exit_code, 1)
        self.assertEqual(self.invested(), 200_000)
        output = self.run_command("tx", "delete", str(payment.id))
        self.assertIn(f"Fund SIP, due {TODAY}, becomes unpaid again.", output)
        self.assertEqual((self.invested(), self.transactions()), (0, []))
        self.assertIn(str(TODAY), self.run_command("subs", "upcoming"))

    def test_paying_also_counts_for_a_linked_goal(self):
        self.shares.account = self.fund
        self.session.flush()

        self.assertIn("counts for your goal Shares", self.run_command("subs", "pay", "Fund SIP"))
        [contribution] = self.session.scalars(select(GoalContribution))
        self.assertEqual(contribution.amount_paise, 200_000)

        [payment] = self.transactions()
        self.run_command("tx", "delete", str(payment.id))
        self.assertEqual(list(self.session.scalars(select(GoalContribution))), [])

    def test_a_transfer_can_be_its_payment(self):
        transfer = ("tx", "add", "2000", "--to", "Fund", "--account", "Bank")

        self.assertIn(f"Fund SIP payment due {TODAY}", self.run_command(*transfer))
        # The next one is a month away, so this is not taken for it.
        self.assertNotIn("Fund SIP", self.run_command(*transfer))

        sip, extra = self.transactions()
        self.assertEqual(sip.subscription.name, "Fund SIP")
        self.assertIsNone(extra.subscription)
        self.assertEqual(self.invested(), 400_000)

    def test_a_transfer_that_is_something_else_leaves_it_unpaid(self):
        self.run_command("tx", "add", "300", "--to", "Fund", "--account", "Bank", answer="n\n")

        self.assertIn(f"due {TODAY}", self.run_command("subs", "alerts"))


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


class EmergencyFundTest(CommandTestCase):
    def test_money_can_be_taken_out(self):
        output = self.run_command("goal", "withdraw", "Rainy day", "1000")

        self.assertIn("Rainy day: ₹3,000.00 of ₹10,000.00.", output)
        self.assertEqual(self.rainy_day.current_amount_paise, 300_000)
        self.assertIn("Build that up first", self.run_command("reserve", "show"))
        self.assertNotIn("--inactive", self.run_command("goal", "withdraw", "Rainy day", "3000"))

    def test_used_up_purchase_can_leave_the_list(self):
        laptop = Goal(
            name="Laptop",
            kind=GoalKind.purchase,
            target_amount_paise=500_000,
            current_amount_paise=500_000,
        )
        self.session.add(laptop)
        self.session.flush()

        self.assertNotIn("--inactive", self.run_command("goal", "withdraw", "Laptop", "4000"))
        output = self.run_command("goal", "withdraw", "Laptop", "1000")
        self.assertIn('pennywise goal edit "Laptop" --inactive', output)

    def test_lower_target_moves_the_rest_to_the_reserve(self):
        edit = ("goal", "edit", "Rainy day", "--target", "3000")

        output = self.run_command(*edit, answer="Less needed\n")

        self.assertIn("₹1,000.00 is more than the new target", output)
        self.assertEqual(self.rainy_day.current_amount_paise, 300_000)
        self.assertEqual(reserve_balance(self.session), 600_000)
        history = self.run_command("reserve", "history")
        self.assertIn("from Rainy day\n       Less needed", history)

    def test_target_it_does_not_reach_needs_no_reason(self):
        self.assertEqual(
            self.run_command("goal", "edit", "Rainy day", "--target", "4000"), "Saved.\n"
        )
        self.assertEqual(reserve_balance(self.session), 500_000)


if __name__ == "__main__":
    unittest.main()
