import unittest
from datetime import date

from app.models import Account, BillingCycle, Envelope, Goal, LapseImpact, Subscription
from app.reports.email_html import alert_html, month_html, text_html
from app.reports.text import (
    alert_report,
    dashboard_text,
    month_email_text,
    month_report,
    next_steps,
    savings_text,
)
from app.services.accounts import Holding, ValueEdit
from app.services.alerts import Alert
from app.services.closing import CategoryResult, EnvelopeResult, MonthSummary
from app.services.goals import GoalProgress
from app.services.insights import CategoryChange, Dashboard, MonthInsights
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
        "envelopes": [],
        "goals": [],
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
        "savings": Savings([], []),
        "large_payments": [],
        "unpaid_count": 0,
        "short_envelopes": [],
        "to_assign": 0,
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
    def test_empty_sections_are_left_out(self):
        html = month_html("2030-01", make_summary(), make_insights())

        self.assertIn("January 2030", html)
        self.assertNotIn("Goals", html)
        self.assertNotIn("Envelopes", html)

    def test_only_overspending_is_red(self):
        overspent = [CategoryResult("Food", 50_000, 60_000)]
        short = [EnvelopeResult(Envelope(name="Repairs"), opening=0, added=100, spent=200)]

        # The example received more income than planned, which is not a problem.
        self.assertNotIn(RED, month_html("2030-01", make_summary(), make_insights()))
        summary = make_summary(categories=overspent)
        self.assertIn(RED, month_html("2030-01", summary, make_insights()))
        self.assertIn(RED, month_html("2030-01", make_summary(envelopes=short), make_insights()))

    def test_text_and_html_show_the_same_notes(self):
        cycle = make_alert(TODAY).cycle
        cycle.subscription = Subscription(name="Music")
        summary = make_summary(flexible_received=70_000, unpaid=[cycle])

        for report in (month_report(summary), month_html("2030-01", summary, make_insights())):
            self.assertIn("Left over: ₹1,500.00, including ₹700.00 of flexible income", report)
            self.assertIn("Unpaid: Music, due 15 January 2030", report)

    def test_using_more_than_was_received_is_said(self):
        text = month_report(make_summary(income_received=10_000))

        self.assertIn("You used ₹300.00 more than you received.", text)

    def test_text_lines_up(self):
        first, income, food, *_ = month_report(make_summary()).splitlines()

        self.assertEqual({len(first), len(income), len(food)}, {75})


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
            savings=Savings([], [Asset("Fund", 90_000, None, None)]),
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
            "₹900.00",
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
        short = EnvelopeResult(Envelope(name="Repairs"), opening=0, added=100, spent=300)
        result = next_steps(make_insights(unpaid_count=2, short_envelopes=[short]))

        self.assertEqual(result.intro, "Before you close January 2030:")
        self.assertEqual(
            [step.command for step in result.steps],
            [
                "pennywise tx list 2030-01",
                'pennywise subs pay "NAME"',
                "pennywise plan save FILE",
                "pennywise close 2030-01",
            ],
        )
        self.assertIn("2 payments are still unpaid", result.steps[1].text)
        self.assertIn("Repairs envelope is ₹2.00 short", result.steps[2].text)

    def test_one_unpaid_payment_reads_naturally(self):
        steps = next_steps(make_insights(unpaid_count=1)).steps

        self.assertIn("1 payment is still unpaid", steps[1].text)

    def test_ready_month_only_needs_a_check_and_the_close(self):
        self.assertEqual(len(next_steps(make_insights()).steps), 2)

    def test_closed_month_points_to_money_that_is_left(self):
        result = next_steps(make_insights(is_closed=True, to_assign=5_000))

        self.assertIn("₹50.00", result.steps[0].text)
        self.assertIn("pennywise assign", result.steps[0].command)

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
            savings=Savings([], [Asset("Fund", 90_000, None, None)]),
            large_payments=[],
            to_assign=5_000,
        )
        text = dashboard_text(dashboard, TODAY)

        for expected in (
            "January 2030 so far",
            "₹100.00 is left",
            "Total due",
            "25%",
            "₹900.00",
            "₹50.00 is left over",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        self.assertNotIn("Large payments", text)

    def test_empty_database_says_what_to_do(self):
        nothing = Dashboard("2030-01", None, None, [], [], Savings([], []), [], to_assign=0)
        text = dashboard_text(nothing, TODAY)

        self.assertIn("pennywise plan save FILE", text)
        self.assertIn("Nothing needs attention.", text)
        self.assertNotIn("Money to assign", text)


def make_progress(name: str, saved: int) -> GoalProgress:
    goal = Goal(name=name, target_amount_paise=100_000)
    return GoalProgress(goal, saved, 1_000, False, date(2031, 3, 1))


def make_holding(value: int = 115_000, note: str | None = "Market went up") -> Holding:
    return Holding(Account(name="Fund"), value, [ValueEdit(TODAY, 100_000, 115_000, note)])


class SavingsTextTest(unittest.TestCase):
    def test_savings_and_investments_are_listed_and_added_up(self):
        fund = Asset("Fund", 115_000, make_holding(), make_progress("Shares", 115_000))
        text = savings_text(Savings([make_progress("Reserve", 25_000)], [fund]))

        for expected in (
            "25% of ₹1,000.00, reached by Mar 2031",
            "edited 2030-01-15  +₹150.00 (+15%)  Market went up",
            "for Shares: 115% of ₹1,000.00, reached",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        self.assertEqual(text.splitlines()[-1].split(), ["Total", "₹1,400.00"])

    def test_possible_double_counting_is_pointed_out_once(self):
        goals = [Asset(n, 1, None, make_progress(n, 1)) for n in ("Gold", "Shares")]
        free = Asset("Fund", 115_000, make_holding(note=None), None)

        text = savings_text(Savings([], [free, *goals]))

        self.assertEqual(text.count("pennywise goal edit"), 1)
        self.assertIn('"Gold" --account "Fund"', text)
        self.assertNotIn("pennywise goal edit", savings_text(Savings([], goals)))

    def test_nothing_yet(self):
        self.assertEqual(savings_text(Savings([], [])), "No savings or investments yet.")

    def test_reports_show_the_last_edit_of_an_investment(self):
        fund = Asset("Fund", 115_000, make_holding(), None)
        insights = make_insights(savings=Savings([], [fund]))
        expected = "₹1,150.00, last edit +15%"

        self.assertIn(expected, month_email_text(make_summary(), insights))
        self.assertIn(expected, month_html("2030-01", make_summary(), insights))


class OtherTextTest(unittest.TestCase):
    def test_piped_text_is_escaped(self):
        self.assertIn("a &lt; b", text_html("Notes", "a < b"))

    def test_alert_text_has_one_line_per_payment_and_a_total(self):
        text = alert_report([make_alert(TODAY), make_alert(TODAY)], TODAY)

        self.assertEqual(len(text.splitlines()), 3)


if __name__ == "__main__":
    unittest.main()
