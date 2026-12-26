import unittest
from decimal import Decimal

from app.core.money import format_inr, split_evenly, to_paise, to_rupees


class ToPaiseTest(unittest.TestCase):
    def test_converts_exactly(self):
        cases = [
            (100, 10_000),
            (0, 0),
            ("19.99", 1_999),
            ("1.500", 150),
            ("-1.5", -150),
            (Decimal("0.01"), 1),
            ("90071992547409.93", 9_007_199_254_740_993),
        ]
        for rupees, paise in cases:
            with self.subTest(rupees=rupees):
                self.assertEqual(to_paise(rupees), paise)

    def test_rejects_invalid_amounts(self):
        cases = [
            1.5, True, None, [], "", "abc", "1,000", "1.005", Decimal("0.001"),
            "1.0000000000000000000000000000000001", "NaN", "sNaN", "Infinity", "1e999",
        ]
        for rupees in cases:
            with self.subTest(rupees=rupees), self.assertRaises(ValueError):
                to_paise(rupees)


class ToRupeesTest(unittest.TestCase):
    def test_converts_exactly(self):
        self.assertEqual(to_rupees(1_999), Decimal("19.99"))
        self.assertEqual(to_rupees(-1), Decimal("-0.01"))


class FormatInrTest(unittest.TestCase):
    def test_indian_grouping(self):
        cases = [
            (0, "₹0.00"),
            (5, "₹0.05"),
            (99_999, "₹999.99"),
            (100_000, "₹1,000.00"),
            (12_345_678, "₹1,23,456.78"),
            (1_000_000_000, "₹1,00,00,000.00"),
            (-100, "-₹1.00"),
        ]
        for paise, text in cases:
            with self.subTest(paise=paise):
                self.assertEqual(format_inr(paise), text)


class SplitEvenlyTest(unittest.TestCase):
    def test_earlier_parts_take_the_extra(self):
        self.assertEqual(split_evenly(101, 3), [34, 34, 33])

    def test_parts_always_add_up(self):
        for total, parts in [(0, 3), (2, 5), (100, 1), (99_999, 12), (-100, 3)]:
            with self.subTest(total=total, parts=parts):
                shares = split_evenly(total, parts)
                self.assertEqual(len(shares), parts)
                self.assertEqual(sum(shares), total)

    def test_rejects_fewer_than_one_part(self):
        for parts in (0, -1):
            with self.subTest(parts=parts), self.assertRaises(ValueError):
                split_evenly(100, parts)


if __name__ == "__main__":
    unittest.main()
