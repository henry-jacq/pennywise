"""Opens the web page against Postgres, without a browser."""

import logging
import unittest
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.models import Account, AccountType, BillingCycle
from app.schemas import TransactionCreate
from app.services.seed import load_seed_file, seed
from app.services.transactions import build_transaction
from tests.database import DatabaseTestCase

ROOT = Path(__file__).parent.parent


@unittest.skipUnless(find_spec("streamlit"), "Streamlit is not installed")
class WebPageTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        logging.disable(logging.WARNING)  # Streamlit warns that there is no browser
        self.addCleanup(logging.disable, logging.NOTSET)

    def open_page(self):
        from streamlit.testing.v1 import AppTest

        # Each session of the page uses this test's connection, so nothing is really saved.
        sessions = sessionmaker(
            self.session.connection(), join_transaction_mode="create_savepoint"
        )
        with patch("app.core.db.SessionLocal", sessions):
            page = AppTest.from_file(str(ROOT / "app" / "web" / "page.py"), default_timeout=60)
            return page.run()

    def test_empty_database_shows_what_is_missing(self):
        page = self.open_page()

        self.assertEqual(list(page.exception), [])
        shown = [text.value for text in page.markdown]
        self.assertIn("Nothing needs attention.", shown)
        self.assertIn("No accounts yet.", shown)

    def test_page_shows_the_data_and_changes_nothing(self):
        seed(self.session, load_seed_file(ROOT / "seed.example.toml"))
        self.session.add(Account(name="Fund", type=AccountType.broker, opening_balance_paise=100))
        entry = TransactionCreate(
            amount="1234.50",
            date=date.today(),
            category="Household",
            account="Example Bank",
            tags=["home"],
        )
        self.session.add(build_transaction(self.session, entry))
        self.session.flush()

        page = self.open_page()

        self.assertEqual(list(page.exception), [])
        metrics = {metric.label: metric.value for metric in page.metric}
        self.assertEqual(metrics["Spent this month"], "No plan yet")
        self.assertEqual(metrics["All accounts"], "₹8,766.50")
        tables = " ".join(table.value.to_string() for table in page.dataframe)
        for expected in ("₹1,234.50", "Music streaming", "Repairs", "Fund", "home"):
            with self.subTest(expected=expected):
                self.assertIn(expected, tables)
        # The page plans upcoming payments in memory, but must not store them.
        self.assertEqual(self.session.scalar(select(func.count(BillingCycle.id))), 0)


if __name__ == "__main__":
    unittest.main()
