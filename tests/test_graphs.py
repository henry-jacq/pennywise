import unittest

from app.models import Goal
from app.reports.graphs import WIDTH, amount_graph, goal_graph, month_graph
from app.reports.text import describe_gain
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
        goal = Goal(name="Bicycle", current_amount_paise=150, target_amount_paise=100)

        self.assertEqual(goal_graph([goal]).count("█"), WIDTH)
        self.assertIn("150%", goal_graph([goal]))


class GainTest(unittest.TestCase):
    def test_gain_loss_and_nothing_put_in(self):
        self.assertEqual(describe_gain(100_000, 112_500), "+₹125.00 (+12.5%)")
        self.assertEqual(describe_gain(100_000, 90_000), "-₹100.00 (-10.0%)")
        self.assertEqual(describe_gain(0, 500), "+₹5.00")


if __name__ == "__main__":
    unittest.main()
