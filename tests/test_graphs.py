import unittest

from app.models import Goal
from app.reports.graphs import WIDTH, amount_graph, goal_graph, month_graph
from app.reports.text import signed_change, signed_percent
from app.services.goals import GoalProgress
from app.services.trends import MonthTotal


class GraphTest(unittest.TestCase):
    def test_bars_are_in_proportion_and_line_up(self):
        lines = amount_graph([("Rent", 1_000), ("Food", 500), ("Tea", 1), ("Fuel", 0)]).splitlines()

        self.assertEqual([line.count("█") for line in lines], [WIDTH, WIDTH // 2, 1, 0])
        self.assertEqual(len({len(line) for line in lines}), 1)

    def test_nothing_to_show_is_empty(self):
        self.assertEqual(amount_graph([]), "")
        self.assertEqual(amount_graph([("Rent", 0)]).count("█"), 0)

    def test_months_share_one_scale(self):
        received, spent = month_graph([MonthTotal("2030-01", 1_000, 500)]).splitlines()

        self.assertEqual((received.count("█"), spent.count("█")), (WIDTH, WIDTH // 2))

    def test_goal_beyond_its_target_fills_the_bar(self):
        goal = Goal(name="Bicycle", target_amount_paise=100)
        graph = goal_graph([GoalProgress(goal, 150, 10, False, None)])

        self.assertEqual(graph.count("█"), WIDTH)
        self.assertIn("150%", graph)


class SignedChangeTest(unittest.TestCase):
    def test_sign_shows_the_direction(self):
        self.assertEqual(signed_change(112_000, 100_000), "+₹120.00 (+12%)")
        self.assertEqual(signed_change(90_000, 100_000), "-₹100.00 (-10%)")
        self.assertEqual(signed_change(100_000, 100_000), "₹0.00 (0%)")

    def test_nothing_to_compare_with_has_no_percentage(self):
        self.assertEqual(signed_change(500, 0), "+₹5.00")
        self.assertEqual(signed_percent(500, -100), "")

    def test_tiny_change_has_no_sign(self):
        self.assertEqual(signed_percent(100_001, 100_000), "0%")


if __name__ == "__main__":
    unittest.main()
