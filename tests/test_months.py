import unittest
from datetime import date

from app.core.months import month_bounds, month_of


class MonthsTest(unittest.TestCase):
    def test_month_of(self):
        self.assertEqual(month_of(date(2030, 1, 31)), "2030-01")

    def test_bounds(self):
        self.assertEqual(month_bounds("2030-02"), (date(2030, 2, 1), date(2030, 3, 1)))
        self.assertEqual(month_bounds("2030-12"), (date(2030, 12, 1), date(2031, 1, 1)))


if __name__ == "__main__":
    unittest.main()
