"""Opens the web page against Postgres, without a browser."""

import logging
import unittest
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.months import month_of
from app.models import Account, AccountType, BillingCycle, CategoryKind, ExpenseCategory
from app.schemas import TransactionCreate
from app.services.accounts import record_value
from app.services.billing import add_months
from app.services.seed import load_seed_file, seed
from app.services.transactions import build_transaction
from app.services.trends import end_of_last_month
from tests.database import DatabaseTestCase

ROOT = Path(__file__).parent.parent
TODAY = date.today()


@unittest.skipUnless(find_spec("streamlit"), "Streamlit is not installed")
class WebPageTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        logging.disable(logging.WARNING)  # Streamlit warns that there is no browser
        self.addCleanup(logging.disable, logging.NOTSET)

    def open_page(self, month: str | None = None, needs_update: bool = False):
        from streamlit.testing.v1 import AppTest

        # Each session of the page uses this test's connection, so nothing is really saved.
        sessions = sessionmaker(
            self.session.connection(), join_transaction_mode="create_savepoint"
        )
        with (
            patch("app.core.db.SessionLocal", sessions),
            patch("app.core.db.needs_update", return_value=needs_update),
        ):
            page = AppTest.from_file(str(ROOT / "app" / "web" / "page.py"), default_timeout=60)
            page.run()
            if month:
                page.selectbox(key="month").select(month).run()
        self.assertEqual(list(page.exception), [])
        self.metrics = {metric.label: metric for metric in page.metric}
        self.tables = " ".join(table.value.to_string() for table in page.dataframe)
        return page

    def color_of(self, metric) -> str:
        colors = metric.proto.DESCRIPTOR.enum_types_by_name["MetricColor"]
        return colors.values_by_number[metric.proto.color].name

    def add_accounts(self) -> None:
        """A bank, an investment and a category, without anything recorded."""
        self.fund = Account(name="Fund", type=AccountType.broker, opening_balance_paise=100_000)
        bank = Account(name="Bank", type=AccountType.bank, opening_balance_paise=1_000_000)
        food = ExpenseCategory(name="Food", kind=CategoryKind.essential)
        self.session.add_all([self.fund, bank, food])
        self.session.flush()

    def spend(self, amount: str, day: date) -> None:
        entry = TransactionCreate(amount=amount, date=day, category="Food", account="Bank")
        self.session.add(build_transaction(self.session, entry))
        self.session.flush()

    def test_old_tables_show_what_to_do_instead_of_an_error(self):
        page = self.open_page(needs_update=True)

        self.assertFalse(page.tabs)
        self.assertIn("pennywise db init", page.error[0].value)

    def test_empty_database_shows_what_is_missing(self):
        page = self.open_page()

        shown = [text.value for text in page.markdown]
        self.assertIn("Nothing needs attention.", shown)
        self.assertIn("No accounts yet.", shown)

    def test_page_shows_the_data_and_changes_nothing(self):
        seed(self.session, load_seed_file(ROOT / "seed.example.toml"))
        self.session.add(Account(name="Fund", type=AccountType.broker, opening_balance_paise=100))
        entry = TransactionCreate(
            amount="1234.50",
            date=TODAY,
            category="Household",
            account="Example Bank",
            tags=["home"],
        )
        self.session.add(build_transaction(self.session, entry))
        self.session.flush()

        self.open_page()

        self.assertEqual(self.metrics["Left of the plan"].value, "No plan yet")
        self.assertEqual(self.metrics["All accounts"].value, "₹8,766.50")
        for expected in ("₹1,234.50", "Music streaming", "Repairs", "Fund", "home"):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.tables)
        # The page plans upcoming payments in memory, but must not store them.
        self.assertEqual(self.session.scalar(select(func.count(BillingCycle.id))), 0)

    def test_more_spending_is_a_red_plus(self):
        self.add_accounts()
        self.spend("100", add_months(TODAY, -1))
        self.spend("150", TODAY)

        self.open_page()

        spent = self.metrics["Spent this month"]
        self.assertEqual((spent.value, spent.delta), ("₹150.00", "+50%"))
        self.assertEqual(self.color_of(spent), "RED")
        self.assertIn("from the same days of", spent.proto.delta_description)
        self.assertIn("+₹50.00 (+50%)", self.tables)

    def test_less_spending_is_a_green_minus(self):
        self.add_accounts()
        self.spend("100", add_months(TODAY, -1))
        self.spend("80", TODAY)

        self.open_page()

        spent = self.metrics["Spent this month"]
        self.assertEqual(spent.delta, "-20%")
        self.assertEqual(self.color_of(spent), "GREEN")

    def test_investment_that_fell_is_a_red_minus_with_its_reason(self):
        self.add_accounts()
        record_value(self.session, self.fund, 90_000, TODAY, "Market fell")
        self.session.flush()

        self.open_page()

        saved = self.metrics["All savings and investments"]
        self.assertEqual((saved.value, saved.delta), ("₹900.00", "-10%"))
        self.assertEqual(self.color_of(saved), "RED")
        self.assertIn("-₹100.00 (-10%)", self.tables)
        self.assertIn("Market fell", self.tables)

    def test_nothing_to_compare_with_shows_no_change(self):
        self.add_accounts()
        self.spend("150", TODAY)

        self.open_page()

        spent = self.metrics["Spent this month"]
        self.assertEqual((spent.value, spent.delta), ("₹150.00", ""))
        self.assertEqual(spent.proto.delta_description, "")

    def test_finished_month_is_compared_with_all_of_the_one_before(self):
        self.add_accounts()
        self.spend("100", end_of_last_month(end_of_last_month(TODAY)))
        self.spend("150", end_of_last_month(TODAY))

        self.open_page(month=month_of(end_of_last_month(TODAY)))

        spent = self.metrics["Spent"]
        self.assertEqual(spent.delta, "+50%")
        self.assertIn("from all of", spent.proto.delta_description)


if __name__ == "__main__":
    unittest.main()
