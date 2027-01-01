"""Opens the web page against Postgres, without a browser."""

import logging
import unittest
from datetime import date, timedelta
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.months import month_of
from app.models import (
    Account,
    AccountType,
    AllocationPlan,
    BillingCycle,
    CategoryKind,
    ExpenseCategory,
    Goal,
    GoalKind,
    PaymentMode,
    PlanStatus,
    ReserveEntry,
    Subscription,
    SubscriptionPrice,
)
from app.schemas import TransactionCreate
from app.services.accounts import record_value
from app.services.billing import add_months
from app.services.reserve import add_to_reserve, pay_from_reserve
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
        self.texts = [text.value for text in [*page.markdown, *page.caption]]
        return page

    def table_with(self, page, column: str) -> list[dict[str, str]]:
        """The rows of the only table that has this column."""
        [rows] = [t.value for t in page.dataframe if column in t.value.columns]
        return rows.to_dict("records")

    def count_charts(self, page) -> int:
        return len(page.get("vega_lite_chart"))

    def color_of(self, metric) -> str:
        colors = metric.proto.DESCRIPTOR.enum_types_by_name["MetricColor"]
        return colors.values_by_number[metric.proto.color].name

    def add_accounts(self) -> None:
        """A bank, an investment and a category, without anything recorded."""
        self.fund = Account(name="Fund", type=AccountType.broker, opening_balance_paise=100_000)
        self.bank = Account(name="Bank", type=AccountType.bank, opening_balance_paise=1_000_000)
        self.food = ExpenseCategory(name="Food", kind=CategoryKind.essential)
        self.session.add_all([self.fund, self.bank, self.food])
        self.session.flush()

    def spend(self, amount: str, day: date, from_reserve: bool = False) -> None:
        entry = TransactionCreate(amount=amount, date=day, category="Food", account="Bank")
        transaction = build_transaction(self.session, entry)
        self.session.add(transaction)
        self.session.flush()
        if from_reserve:
            pay_from_reserve(self.session, transaction)
            self.session.flush()

    def put_in_reserve(self, amount_paise: int, day: date, note: str | None = None) -> None:
        add_to_reserve(self.session, amount_paise, day, note)
        self.session.flush()

    def subscribe(
        self,
        name: str,
        amount_paise: int,
        category: ExpenseCategory | None = None,
        investment: Account | None = None,
    ) -> None:
        """Paid every month, for the first time today."""
        self.session.add(
            Subscription(
                name=name,
                category=category,
                investment=investment,
                account=self.bank,
                anchor_date=TODAY,
                payment_mode=PaymentMode.auto_debit,
                prices=[SubscriptionPrice(amount_paise=amount_paise, effective_from=TODAY)],
            )
        )
        self.session.flush()

    def count(self, model: type[BillingCycle] | type[ReserveEntry]) -> int:
        return self.session.scalar(select(func.count(model.id))) or 0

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
        for expected in ("₹1,234.50", "Music streaming", "Savings so far", "Fund", "home"):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.tables)
        # The page plans upcoming payments in memory, but must not store them.
        self.assertEqual(self.count(BillingCycle), 0)
        self.assertEqual(self.count(ReserveEntry), 1)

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

    def test_reserve_shows_its_change_and_history(self):
        self.add_accounts()
        last_month = end_of_last_month(TODAY)
        self.put_in_reserve(100_000, last_month, "Savings so far")
        self.spend("250", TODAY, from_reserve=True)

        page = self.open_page()

        reserve = self.metrics["Reserve"]
        self.assertEqual((reserve.value, reserve.delta), ("₹750.00", "-25%"))
        self.assertEqual(self.color_of(reserve), "RED")
        self.assertIn("from the end of", reserve.proto.delta_description)
        self.assertEqual(self.metrics["In the reserve"].value, "₹750.00")
        self.assertEqual(self.count_charts(page), 2)  # the other one is on the overview
        newest, oldest = self.table_with(page, "Held after")
        self.assertEqual(
            (newest["Change"], newest["Held after"]), ("-₹250.00 (-25%)", "₹750.00")
        )
        self.assertIn("Food", newest["Why"])
        self.assertEqual((oldest["Change"], oldest["Why"]), ("+₹1,000.00", "Savings so far"))

    def test_reserve_that_grew_is_green(self):
        self.put_in_reserve(100_000, end_of_last_month(TODAY))
        self.put_in_reserve(20_000, TODAY)

        self.open_page()

        reserve = self.metrics["Reserve"]
        self.assertEqual((reserve.value, reserve.delta), ("₹1,200.00", "+20%"))
        self.assertEqual(self.color_of(reserve), "GREEN")

    def test_empty_reserve_says_how_it_fills(self):
        page = self.open_page()

        self.assertEqual(self.metrics["Reserve"].value, "₹0.00")
        self.assertNotIn("In the reserve", self.metrics)
        self.assertIn("Nothing yet. Each month you close adds what it left over.", self.texts)
        self.assertFalse(page.code)

    def test_negative_reserve_shows_what_used_it_up_and_gives_no_advice(self):
        last_month = end_of_last_month(TODAY)
        self.put_in_reserve(100_000, last_month - timedelta(days=1))
        self.session.add(
            ReserveEntry(
                entry_date=last_month, month=month_of(last_month), amount_paise=-150_000
            )
        )
        self.session.flush()

        page = self.open_page()

        reserve = self.metrics["Reserve"]
        self.assertEqual((reserve.value, reserve.delta), ("-₹500.00", ""))
        newest = self.table_with(page, "Held after")[0]
        self.assertEqual(newest["Held after"], "-₹500.00")
        self.assertIn("used more than it received", newest["Why"])
        self.assertFalse(page.code)

    def test_advice_is_to_build_the_emergency_fund_first(self):
        fund = Goal(name="Rainy day", kind=GoalKind.emergency_fund, target_amount_paise=500_000)
        self.session.add(fund)
        self.put_in_reserve(100_000, TODAY)

        page = self.open_page()

        self.assertEqual(self.count_charts(page), 1)  # one day in the reserve has no chart
        [command] = page.code
        self.assertEqual(command.value, 'pennywise reserve give AMOUNT --goal "Rainy day"')

    def test_expense_from_the_reserve_is_recognisable(self):
        self.add_accounts()
        self.put_in_reserve(100_000, TODAY)
        self.spend("250", TODAY, from_reserve=True)
        self.spend("40", TODAY)

        page = self.open_page()

        types = [row["Type"] for row in self.table_with(page, "Tags")]
        self.assertEqual(types, ["from the reserve", "outflow"])
        self.assertEqual(self.metrics["Spent"].value, "₹40.00")

    def test_month_that_used_the_reserve_is_not_called_overspent(self):
        self.add_accounts()
        self.session.add(
            AllocationPlan(
                month=month_of(TODAY),
                allocatable_income_paise=50_000,
                reserve_paise=50_000,
                status=PlanStatus.active,
            )
        )
        self.spend("250", TODAY)

        page = self.open_page()

        [saved] = self.table_with(page, "Difference")
        self.assertEqual(
            (saved["Name"], saved["Planned"], saved["Added"], saved["Difference"], saved["Note"]),
            ("Reserve", "₹500.00", "-₹250.00", "-₹750.00", "Taken out"),
        )
        food = self.table_with(page, "Actual")[1]
        self.assertEqual((food["Name"], food["Note"]), ("Food", "Overspent"))

    def test_regular_investment_is_not_a_cost(self):
        self.add_accounts()
        self.subscribe("Lunch box", 90_000, category=self.food)
        self.subscribe("Fund SIP", 200_000, investment=self.fund)

        page = self.open_page()

        self.assertEqual(self.metrics["All subscriptions, per month"].value, "₹900.00")
        self.assertEqual([r["Name"] for r in self.table_with(page, "Per year")], ["Lunch box"])
        [sip] = self.table_with(page, "Into")
        self.assertEqual(
            (sip["Name"], sip["Into"], sip["Per month"], sip["Next payment"]),
            ("Fund SIP", "Fund", "₹2,000.00", "₹2,000.00"),
        )
        self.assertTrue(sip["Due"])
        self.assertEqual(self.count(BillingCycle), 0)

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
