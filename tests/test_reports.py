import unittest
from datetime import date

from app.models import (
    Account,
    BillingCycle,
    ExpenseCategory,
    Goal,
    GoalContribution,
    LapseImpact,
    ReserveEntry,
    Subscription,
    Transaction,
    TxnDirection,
)
from app.reports.email_html import alert_html, month_html, text_html
from app.reports.text import (
    alert_report,
    dashboard_text,
    describe_reserve_entry,
    month_email_text,
    month_report,
    next_steps,
    reserve_advice,
    reserve_history_text,
    savings_text,
)
from app.services.accounts import Holding, ValueEdit
from app.services.alerts import Alert
from app.services.closing import CategoryResult, MonthSummary, SetAside
from app.services.goals import GoalProgress
from app.services.insights import CategoryChange, Dashboard, MonthInsights
from app.services.reserve import ReserveStep
from app.services.savings import Asset, Savings

TODAY = date(2030, 1, 15)
RED = "#b42318"


def make_alert(due: date, impact: LapseImpact = LapseImpact.none, name: str = "Music") -> Alert:
    subscription = Subscription(name=name, lapse_impact=impact, grace_days=2)
    return Alert(subscription, BillingCycle(due_date=due, expected_amount_paise=9_950))


def make_summary(**changes) -> MonthSummary:
    values = {
        "income_planned": 100_000,
        "income_received": 120_000,
        "flexible_received": 0,
        "categories": [CategoryResult("Food", 50_000, 40_000)],
        "goals": [],
        "investments": [],
        "reserve_planned": 50_000,
        "reserve_added": 80_000,
        "reserve_spent": 0,
        "unpaid": [],
        "accruals": [],
    }
    return MonthSummary(**(values | changes))


def make_insights(**changes) -> MonthInsights:
    values = {
        "month": "2030-01",
        "is_closed": False,
        "spent": 40_000,
        "planned": 50_000,
        "previous_month": "2029-12",
        "changes": [],
        "goals": [],
        "savings": Savings(0, [], []),
        "large_payments": [],
        "unpaid_count": 0,
    }
    return MonthInsights(**(values | changes))


class AlertHtmlTest(unittest.TestCase):
    def test_says_when_each_payment_is_due(self):
        cases = [
            (date(2030, 1, 14), "Overdue since 14 January 2030"),
            (TODAY, "Due today"),
            (date(2030, 1, 16), "Due tomorrow"),
            (date(2030, 1, 18), "Due in 3 days, on 18 January 2030"),
        ]
        for due, expected in cases:
            with self.subTest(due=due):
                self.assertIn(expected, alert_html([make_alert(due)], TODAY))

    def test_only_overdue_is_red(self):
        self.assertIn(RED, alert_html([make_alert(date(2030, 1, 14))], TODAY))
        self.assertNotIn(RED, alert_html([make_alert(TODAY)], TODAY))

    def test_title_counts_the_payments(self):
        alert = make_alert(TODAY)

        self.assertIn("1 payment needs attention", alert_html([alert], TODAY))
        self.assertIn("2 payments need attention", alert_html([alert, alert], TODAY))

    def test_total_adds_up_every_payment(self):
        alerts = [make_alert(TODAY), make_alert(TODAY)]

        self.assertIn("₹199.00", alert_html(alerts, TODAY))
        self.assertIn("₹199.00", alert_report(alerts, TODAY).splitlines()[-1])
        self.assertEqual(alert_report([], TODAY), "")

    def test_consequence_is_shown(self):
        html = alert_html([make_alert(TODAY, LapseImpact.data_loss)], TODAY)

        self.assertIn("You lose data after 17 January 2030", html)

    def test_names_are_escaped(self):
        html = alert_html([make_alert(TODAY, name="<b>A&B</b>")], TODAY)

        self.assertIn("&lt;b&gt;A&amp;B&lt;/b&gt;", html)


class MonthReportTest(unittest.TestCase):
    def test_savings_show_the_reserve_goals_and_investments(self):
        summary = make_summary(
            goals=[SetAside("Laptop", 10_000, 0)], investments=[SetAside("Fund", 0, 20_000)]
        )
        html = month_html("2030-01", summary, make_insights())

        self.assertIn("January 2030", html)
        _, savings, _ = month_report(summary).split("\n\n")
        self.assertEqual(
            [line.split() for line in savings.splitlines()],
            [
                ["Savings", "Planned", "Added", "Difference"],
                ["Reserve", "₹500.00", "₹800.00", "₹300.00"],
                ["Laptop", "₹100.00", "₹0.00", "-₹100.00"],
                ["Fund", "₹0.00", "₹200.00", "₹200.00"],
            ],
        )
        for expected in ("Difference", "Reserve", "Laptop", "Fund", "-₹100.00"):
            self.assertIn(expected, html)

    def test_only_overspending_and_taking_out_is_red(self):
        fine = [
            {},  # more income than planned
            {"goals": [SetAside("Laptop", 10_000, 0)]},  # less was added than planned
            {"investments": [SetAside("Fund", 0, 20_000)]},  # more was added than planned
            {"reserve_added": 0},
        ]
        problems = [
            {"categories": [CategoryResult("Food", 50_000, 60_000)]},
            {"goals": [SetAside("Laptop", 0, -10_000)]},
            {"investments": [SetAside("Fund", 0, -20_000)]},
            {"reserve_added": -1},
        ]
        for changes in fine:
            with self.subTest(changes=changes):
                html = month_html("2030-01", make_summary(**changes), make_insights())
                self.assertNotIn(RED, html)
        for changes in problems:
            with self.subTest(changes=changes):
                html = month_html("2030-01", make_summary(**changes), make_insights())
                self.assertEqual(html.count(RED), 1)

    def test_text_and_html_show_the_same_notes(self):
        cycle = make_alert(TODAY).cycle
        cycle.subscription = Subscription(name="Music")
        summary = make_summary(
            reserve_added=150_000, reserve_spent=5_000, flexible_received=70_000, unpaid=[cycle]
        )

        for report in (month_report(summary), month_html("2030-01", summary, make_insights())):
            self.assertIn(
                "Left over for the reserve: ₹1,500.00, including ₹700.00 of flexible income", report
            )
            self.assertIn("Paid from the reserve: ₹50.00", report)
            self.assertIn("Unpaid: Music, due 15 January 2030", report)

    def test_flexible_income_that_was_used_is_not_left_over(self):
        text = month_report(make_summary(reserve_added=30_000, flexible_received=70_000))

        self.assertTrue(text.endswith("Left over for the reserve: ₹300.00"))

    def test_using_more_than_was_received_is_said(self):
        text = month_report(make_summary(reserve_added=-30_000))

        self.assertIn(
            "You used ₹300.00 more than you received, so the reserve pays for it.", text
        )
        self.assertNotIn("Left over", text)

    def test_nothing_left_over_needs_no_note(self):
        text = month_report(make_summary(reserve_added=0))

        self.assertNotIn("reserve", text)

    def test_text_lines_up(self):
        lines = month_report(make_summary(reserve_added=0)).splitlines()

        self.assertEqual({len(line) for line in lines if line}, {75})


class MonthInsightsTest(unittest.TestCase):
    def test_both_versions_show_everything(self):
        goal = Goal(
            name="Laptop <new>",
            current_amount_paise=25_000,
            target_amount_paise=100_000,
        )
        cycle = make_alert(date(2030, 2, 10)).cycle
        cycle.subscription = Subscription(name="Insurance")
        insights = make_insights(
            changes=[CategoryChange("Food", 5_000), CategoryChange("Fuel", -2_000)],
            goals=[GoalProgress(goal, 25_000, 1_000, False, date(2031, 3, 1))],
            savings=Savings(120_000, [], [Asset("Fund", 90_000, None, None)]),
            large_payments=[cycle],
        )
        text = month_email_text(make_summary(), insights)
        html = month_html("2030-01", make_summary(), insights)

        for expected in (
            "You spent ₹400.00 of the ₹500.00 you planned, so ₹100.00 is left.",
            "Compared with December 2029",
            "₹50.00 more",
            "₹20.00 less",
            "Savings and investments",
            "₹1,200.00",
            "₹900.00",
            "₹2,100.00",
            "25%, reached by Mar 2031",
            "₹99.50 on 10 February 2030",
            "pennywise close 2030-01",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
                self.assertIn(expected, html)
        self.assertIn("Laptop &lt;new&gt;", html)

    def test_result_says_how_much_was_overspent(self):
        text = month_email_text(make_summary(), make_insights(spent=60_000))

        expected = "You spent ₹600.00, which is ₹100.00 more than the ₹500.00 you planned."
        self.assertIn(expected, text)

    def test_empty_blocks_are_left_out(self):
        text = month_email_text(make_summary(), make_insights())

        for title in ("Compared", "Goal progress", "Large payments"):
            self.assertNotIn(title, text)

    def test_next_steps_say_what_is_left_before_closing(self):
        result = next_steps(make_insights(unpaid_count=2))

        self.assertEqual(result.intro, "Before you close January 2030:")
        self.assertEqual(
            [step.command for step in result.steps],
            [
                "pennywise tx list 2030-01",
                'pennywise subs pay "NAME"',
                "pennywise close 2030-01",
            ],
        )
        self.assertIn("2 payments are still unpaid", result.steps[1].text)

    def test_one_unpaid_payment_reads_naturally(self):
        steps = next_steps(make_insights(unpaid_count=1)).steps

        self.assertIn("1 payment is still unpaid", steps[1].text)

    def test_ready_month_only_needs_a_check_and_the_close(self):
        self.assertEqual(len(next_steps(make_insights()).steps), 2)

    def test_closed_month_says_what_the_reserve_can_do(self):
        result = next_steps(make_insights(is_closed=True, savings=Savings(5_000, [], [])))

        self.assertIn("Your reserve can do more", result.intro)
        self.assertIn("₹50.00", result.steps[0].text)

    def test_closed_month_has_nothing_left_to_do(self):
        insights = make_insights(is_closed=True, unpaid_count=2)

        self.assertEqual(next_steps(insights).steps, [])
        for report in (
            month_email_text(make_summary(), insights),
            month_html("2030-01", make_summary(), insights),
        ):
            self.assertIn("January 2030 is closed. There is nothing left to do.", report)


class DashboardTextTest(unittest.TestCase):
    def test_everything_is_on_one_screen(self):
        goal = Goal(name="Laptop", current_amount_paise=25_000, target_amount_paise=100_000)
        dashboard = Dashboard(
            month="2030-01",
            spent=40_000,
            planned=50_000,
            alerts=[make_alert(TODAY)],
            goals=[GoalProgress(goal, 25_000, 1_000, False, date(2031, 3, 1))],
            savings=Savings(5_000, [make_progress("Rainy day", 25_000)], []),
            large_payments=[],
        )
        text = dashboard_text(dashboard, TODAY)

        for expected in (
            "January 2030 so far",
            "₹100.00 is left",
            "Total due",
            "25%",
            "₹250.00, 25% of its goal, reached by Mar 2031",
            "The reserve holds ₹50.00, and Rainy day is at 25%.",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        self.assertNotIn("Large payments", text)

    def test_empty_database_says_what_to_do(self):
        nothing = Dashboard("2030-01", None, None, [], [], Savings(0, [], []), [])
        text = dashboard_text(nothing, TODAY)

        self.assertIn("pennywise plan save FILE", text)
        self.assertIn("Nothing needs attention.", text)
        self.assertNotIn("What to do next", text)


def make_progress(name: str, saved: int) -> GoalProgress:
    goal = Goal(name=name, target_amount_paise=100_000)
    return GoalProgress(goal, saved, 1_000, False, date(2031, 3, 1))


def make_holding(value: int = 115_000, note: str | None = "Market went up") -> Holding:
    return Holding(Account(name="Fund"), value, [ValueEdit(TODAY, 100_000, 115_000, note)])


class SavingsTextTest(unittest.TestCase):
    def test_savings_and_investments_are_listed_and_added_up(self):
        fund = Asset("Fund", 115_000, make_holding(), make_progress("Shares", 115_000))
        text = savings_text(Savings(30_000, [make_progress("Rainy day", 25_000)], [fund]))

        for expected in (
            "25% of ₹1,000.00, reached by Mar 2031",
            "edited 2030-01-15  +₹150.00 (+15%)  Market went up",
            "for Shares: 115% of ₹1,000.00, reached",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        parts = [part.splitlines()[0].split() for part in text.split("\n\n")]
        self.assertEqual(
            parts, [["Reserve", "₹300.00"], ["Goals"], ["Investments"], ["Total", "₹1,700.00"]]
        )
        self.assertIn("pennywise goal list", text)

    def test_possible_double_counting_is_pointed_out_once(self):
        goals = [Asset(n, 1, None, make_progress(n, 1)) for n in ("Gold", "Shares")]
        free = Asset("Fund", 115_000, make_holding(note=None), None)

        text = savings_text(Savings(0, [], [free, *goals]))

        self.assertEqual(text.count("pennywise goal edit"), 1)
        self.assertIn('"Gold" --account "Fund"', text)
        self.assertNotIn("pennywise goal edit", savings_text(Savings(0, [], goals)))

    def test_nothing_yet(self):
        lines = [line.split() for line in savings_text(Savings(0, [], [])).splitlines()]
        self.assertEqual(lines[:3], [["Reserve", "₹0.00"], [], ["Total", "₹0.00"]])

    def test_reports_show_the_last_edit_of_an_investment(self):
        fund = Asset("Fund", 115_000, make_holding(), None)
        insights = make_insights(savings=Savings(0, [], [fund]))
        expected = "₹1,150.00, last edit +15%"

        self.assertIn(expected, month_email_text(make_summary(), insights))
        self.assertIn(expected, month_html("2030-01", make_summary(), insights))


class ReserveAdviceTest(unittest.TestCase):
    def test_emergency_fund_comes_first(self):
        fund = Asset("Fund", 115_000, make_holding(), None)
        savings = Savings(
            5_000, [make_progress("Full", 100_000), make_progress("Rainy day", 99_999)], [fund]
        )

        self.assertEqual(
            reserve_advice(savings).command, 'pennywise reserve give AMOUNT --goal "Rainy day"'
        )

    def test_then_an_investment(self):
        full = [make_progress("Rainy day", 100_000)]
        fund = Asset("Fund", 115_000, make_holding(), None)
        # A goal that is not kept in an account cannot get invested money.
        goal = Asset("Gold", 1, None, make_progress("Gold", 1))

        self.assertIn("--invest", reserve_advice(Savings(5_000, full, [fund])).command)
        self.assertEqual(
            reserve_advice(Savings(5_000, full, [goal])).command, 'pennywise invest add "NAME"'
        )

    def test_empty_reserve_can_do_nothing(self):
        for held in (0, -5_000):
            with self.subTest(held=held):
                self.assertIsNone(reserve_advice(Savings(held, [], [])))


class ReserveHistoryTest(unittest.TestCase):
    def entry(self, amount: int, **details) -> ReserveEntry:
        return ReserveEntry(id=12, entry_date=TODAY, amount_paise=amount, **details)

    def expense(self, note: str | None) -> Transaction:
        return Transaction(
            direction=TxnDirection.outflow,
            category=ExpenseCategory(name="Household"),
            description=note,
        )

    def test_every_kind_of_entry_says_where_the_money_came_from_or_went(self):
        goal = Goal(name="Rainy day")
        transfer = Transaction(
            direction=TxnDirection.transfer,
            counter_account=Account(name="Fund"),
            description="From the reserve",
        )
        cases = [
            (self.entry(100, month="2030-01"), "January 2030 left over"),
            (self.entry(-100, month="2030-01"), "January 2030 used more than it received"),
            (self.entry(-100, contribution=GoalContribution(goal=goal)), "to Rainy day"),
            (
                self.entry(100, contribution=GoalContribution(goal=goal), note="Enough"),
                "from Rainy day  Enough",
            ),
            (self.entry(-100, transaction=self.expense(None)), "Household"),
            (self.entry(-100, transaction=self.expense("Plumber")), "Household  Plumber"),
            (self.entry(-100, transaction=transfer), "to Fund"),
            (self.entry(100, note="Counted it"), "Counted it"),
            (self.entry(100), "entered by hand"),
        ]
        for entry, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(describe_reserve_entry(entry), expected)

    def test_a_long_note_leaves_the_columns_intact(self):
        long = self.entry(-12_345_678, note="because " * 40 + "\nof this")
        steps = [ReserveStep(self.entry(100), 100), ReserveStep(long, -12_345_578)]

        header, first, second, *notes = reserve_history_text(steps).splitlines()

        width = len(header)
        self.assertEqual(first[:width].split(), ["12", "2030-01-15", "+₹1.00", "₹1.00"])
        self.assertTrue(first[:width].endswith("  ₹1.00"))
        self.assertTrue(second[:width].endswith("  -₹1,23,456.78   -₹1,23,455.78"))
        self.assertGreater(len(notes), 1)
        self.assertTrue(all(note.startswith(" " * 7) and len(note) <= 80 for note in notes))
        self.assertTrue(notes[-1].endswith("of this"))


class OtherTextTest(unittest.TestCase):
    def test_piped_text_is_escaped(self):
        self.assertIn("a &lt; b", text_html("Notes", "a < b"))

    def test_alert_text_has_one_line_per_payment_and_a_total(self):
        text = alert_report([make_alert(TODAY), make_alert(TODAY)], TODAY)

        self.assertEqual(len(text.splitlines()), 3)


if __name__ == "__main__":
    unittest.main()
