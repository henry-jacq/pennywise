import unittest
from datetime import date

from app.models import Goal, GoalContribution, GoalKind
from app.services.goals import above_target, contribute, forecast, observed_pace

TODAY = date(2030, 6, 15)


def make_goal(
    saved: int = 0, planned: int = 1_000, kind: GoalKind = GoalKind.purchase
) -> Goal:
    return Goal(
        name="Rainy day fund",
        kind=kind,
        target_amount_paise=10_000,
        current_amount_paise=saved,
        monthly_contribution_paise=planned,
    )


def contributions(**by_month: int) -> list[GoalContribution]:
    """contributions(m2030_05=100) means 100 paise in 2030-05."""
    return [
        GoalContribution(month=name[1:].replace("_", "-"), amount_paise=amount)
        for name, amount in by_month.items()
    ]


class ObservedPaceTest(unittest.TestCase):
    def test_recent_months_are_averaged(self):
        cases = [
            ("nothing yet", {}, None),
            ("first month", {"m2030_06": 900}, 900),
            ("this month not started", {"m2030_04": 100, "m2030_05": 300}, 200),
            ("only the last three", {"m2030_01": 9_000, "m2030_05": 300, "m2030_06": 300}, 200),
            ("stopped", {"m2030_01": 9_000}, 0),
            ("later months do not count", {"m2030_05": 300, "m2030_07": 900}, 300),
            ("money used", {"m2030_05": 300, "m2030_06": -500}, 300),
            ("only money used", {"m2030_06": -500}, None),
        ]
        for name, months, pace in cases:
            with self.subTest(name):
                self.assertEqual(observed_pace(contributions(**months), TODAY), pace)

    def test_wrong_entry_that_was_taken_out_again_does_not_count(self):
        entries = [("2030-05", 300), ("2030-06", 9_000), ("2030-06", -9_000), ("2030-06", 900)]
        mistake = [GoalContribution(month=month, amount_paise=paise) for month, paise in entries]

        self.assertEqual(observed_pace(mistake, TODAY), 600)
        self.assertEqual(observed_pace(mistake[:3], TODAY), 300)

    def test_window_crosses_the_year(self):
        recent = contributions(m2029_11=300, m2029_12=300, m2030_01=300)
        self.assertEqual(observed_pace(recent, date(2030, 1, 5)), 300)


class ForecastTest(unittest.TestCase):
    def test_planned_pace_until_the_first_contribution(self):
        result = forecast(make_goal(), 0, TODAY)

        self.assertTrue(result.is_planned_pace)
        self.assertEqual(result.reached_by, date(2031, 4, 1))

    def test_actual_pace_replaces_the_plan(self):
        goal = make_goal()
        contribute(goal, 2_000, TODAY)
        result = forecast(goal, goal.current_amount_paise, TODAY)

        self.assertFalse(result.is_planned_pace)
        self.assertEqual(result.monthly_paise, 2_000)
        self.assertEqual(result.reached_by, date(2030, 10, 1))

    def test_stalled_goal_has_no_date(self):
        goal = make_goal(saved=500)
        goal.contributions = contributions(m2030_01=500)

        self.assertIsNone(forecast(goal, goal.current_amount_paise, TODAY).reached_by)


class ContributeTest(unittest.TestCase):
    def test_add_and_withdraw_change_the_balance(self):
        goal = make_goal(saved=500)
        contribute(goal, 300, TODAY)
        contribute(goal, -800, TODAY)

        self.assertEqual(goal.current_amount_paise, 0)
        self.assertEqual([c.amount_paise for c in goal.contributions], [300, -800])
        self.assertEqual(goal.contributions[0].month, "2030-06")

    def test_cannot_withdraw_more_than_saved(self):
        goal = make_goal(saved=500)

        with self.assertRaisesRegex(ValueError, "does not hold that much"):
            contribute(goal, -501, TODAY)
        self.assertEqual(goal.current_amount_paise, 500)

    def test_emergency_fund_is_used_like_any_goal(self):
        goal = make_goal(saved=500, kind=GoalKind.emergency_fund)
        contribute(goal, -500, TODAY)
        self.assertEqual(goal.current_amount_paise, 0)

        with self.assertRaisesRegex(ValueError, "does not hold that much"):
            contribute(goal, -1, TODAY)


class AboveTargetTest(unittest.TestCase):
    def test_only_an_emergency_fund_gives_up_what_it_does_not_need(self):
        cases = [
            (GoalKind.emergency_fund, 300, 200),
            (GoalKind.emergency_fund, 500, 0),
            (GoalKind.emergency_fund, 900, 0),
            (GoalKind.purchase, 300, 0),
            (GoalKind.investment, 300, 0),
        ]
        for kind, target, extra in cases:
            with self.subTest(kind=kind, target=target):
                self.assertEqual(above_target(make_goal(saved=500, kind=kind), target), extra)


if __name__ == "__main__":
    unittest.main()
