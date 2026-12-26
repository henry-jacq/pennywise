"""Runs build_plan() against Postgres."""

import unittest
from pathlib import Path

from app.services.planning import build_plan, load_plan_file
from app.services.seed import load_seed_file, seed
from tests.database import DatabaseTestCase

ROOT = Path(__file__).parent.parent


class BuildPlanDatabaseTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        seed(self.session, load_seed_file(ROOT / "seed.example.toml"))
        self.plan_file = load_plan_file(ROOT / "plan.example.yaml")

    def test_example_plan_uses_all_income_except_flexible(self):
        plan = build_plan(self.session, self.plan_file)

        self.assertEqual(plan.allocatable_income, 1_000_000)
        self.assertEqual(len(plan.lines), 4)

    def test_gap_is_stated_exactly(self):
        cases = [(-50, "leaves ₹0.50 unallocated"), (50, "over-allocated by ₹0.50")]
        for change, message in cases:
            plan_file = self.plan_file.model_copy(deep=True)
            plan_file.lines[0].amount += change
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                build_plan(self.session, plan_file)

    def test_unknown_name_is_reported(self):
        self.plan_file.lines[0].category = "Nope"

        with self.assertRaisesRegex(ValueError, "unknown category 'Nope'"):
            build_plan(self.session, self.plan_file)


if __name__ == "__main__":
    unittest.main()
