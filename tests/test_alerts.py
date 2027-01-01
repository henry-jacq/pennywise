import unittest
from datetime import date

from app.models import BillingCycle, CycleStatus, LapseImpact, Subscription
from app.services.alerts import WORST_FIRST, payment_alerts

TODAY = date(2030, 1, 15)


def make_subscription(
    name: str, due: date, impact: LapseImpact = LapseImpact.none, grace: int = 0
) -> Subscription:
    return Subscription(
        name=name,
        reminder_days_before=3,
        grace_days=grace,
        lapse_impact=impact,
        cycles=[BillingCycle(due_date=due, status=CycleStatus.upcoming)],
    )


class PaymentAlertsTest(unittest.TestCase):
    def test_starts_on_the_first_reminder_day(self):
        soon = make_subscription("Soon", date(2030, 1, 18))
        later = make_subscription("Later", date(2030, 1, 19))
        overdue = make_subscription("Overdue", date(2030, 1, 1))

        names = [a.subscription.name for a in payment_alerts([soon, later, overdue], TODAY)]
        self.assertEqual(names, ["Overdue", "Soon"])

    def test_regular_investment_is_included(self):
        sip = make_subscription("SIP", TODAY)
        sip.investment_id = 1

        self.assertEqual(len(payment_alerts([sip], TODAY)), 1)

    def test_paid_subscription_is_silent(self):
        subscription = make_subscription("Paid", TODAY)
        subscription.cycles[0].status = CycleStatus.paid

        self.assertEqual(payment_alerts([subscription], TODAY), [])

    def test_worst_consequence_comes_first(self):
        stops = make_subscription("Stops", date(2030, 1, 1), LapseImpact.service_stops)
        loses = make_subscription("Loses data", date(2030, 1, 16), LapseImpact.data_loss)

        alerts = payment_alerts([stops, loses], TODAY)
        self.assertEqual(alerts[0].subscription.name, "Loses data")

    def test_grace_days_extend_the_last_safe_day(self):
        (alert,) = payment_alerts([make_subscription("Grace", date(2030, 1, 14), grace=5)], TODAY)

        self.assertEqual(alert.last_safe_day, date(2030, 1, 19))

    def test_every_impact_has_a_rank(self):
        self.assertEqual(set(WORST_FIRST), set(LapseImpact))


if __name__ == "__main__":
    unittest.main()
