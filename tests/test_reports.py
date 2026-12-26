import unittest
from datetime import date

from app.models import BillingCycle, Envelope, LapseImpact, Subscription
from app.reports.email_html import alert_html, month_html, text_html
from app.reports.text import alert_report, month_report
from app.services.alerts import Alert
from app.services.closing import CategoryResult, EnvelopeResult, MonthSummary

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

    def test_consequence_is_shown(self):
        html = alert_html([make_alert(TODAY, LapseImpact.data_loss)], TODAY)

        self.assertIn("You lose data after 17 January 2030", html)

    def test_names_are_escaped(self):
        html = alert_html([make_alert(TODAY, name="<b>A&B</b>")], TODAY)

        self.assertIn("&lt;b&gt;A&amp;B&lt;/b&gt;", html)


class MonthReportTest(unittest.TestCase):
    def test_empty_sections_are_left_out(self):
        html = month_html("2030-01", make_summary())

        self.assertIn("January 2030", html)
        self.assertNotIn("Goals", html)
        self.assertNotIn("Envelopes", html)

    def test_only_overspending_is_red(self):
        overspent = [CategoryResult("Food", 50_000, 60_000)]
        short = [EnvelopeResult(Envelope(name="Repairs", current_balance_paise=0), 100, 200)]

        # The example received more income than planned, which is not a problem.
        self.assertNotIn(RED, month_html("2030-01", make_summary()))
        self.assertIn(RED, month_html("2030-01", make_summary(categories=overspent)))
        self.assertIn(RED, month_html("2030-01", make_summary(envelopes=short)))

    def test_text_and_html_show_the_same_notes(self):
        cycle = make_alert(TODAY).cycle
        cycle.subscription = Subscription(name="Music")
        summary = make_summary(flexible_received=70_000, unpaid=[cycle])

        for report in (month_report(summary), month_html("2030-01", summary)):
            self.assertIn("Flexible income to assign: ₹700.00", report)
            self.assertIn("Unpaid: Music, due 15 January 2030", report)

    def test_text_lines_up(self):
        first, income, food = month_report(make_summary()).splitlines()

        self.assertEqual({len(first), len(income), len(food)}, {75})


class OtherTextTest(unittest.TestCase):
    def test_piped_text_is_escaped(self):
        self.assertIn("a &lt; b", text_html("Notes", "a < b"))

    def test_alert_text_keeps_one_line_per_payment(self):
        text = alert_report([make_alert(TODAY), make_alert(TODAY)], TODAY)

        self.assertEqual(len(text.splitlines()), 2)


if __name__ == "__main__":
    unittest.main()
