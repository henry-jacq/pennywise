"""Runs build_plan() against Postgres."""

import unittest
from pathlib import Path

from app.models import Account, AccountType, Goal, GoalKind, PlanTargetType
from app.services.planning import build_plan, find_plan, line_name, load_plan_file, save_plan
from app.services.savings import link_goal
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
        self.assertEqual(plan.reserve, 20_000)
        self.assertEqual(len(plan.lines), 3)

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

    def test_investment_is_planned_by_name_until_a_goal_is_linked(self):
        fund = Account(name="Fund", type=AccountType.broker)
        goal = Goal(name="Shares", kind=GoalKind.investment, target_amount_paise=100)
        self.session.add_all([fund, goal])
        self.session.flush()
        line = self.plan_file.lines[2]
        line.goal, line.investment = None, "Fund"

        plan = build_plan(self.session, self.plan_file)
        self.assertEqual(
            (plan.lines[2].target_type, plan.lines[2].target_id),
            (PlanTargetType.investment, fund.id),
        )

        link_goal(self.session, goal, fund)
        with self.assertRaisesRegex(ValueError, "unknown investment 'Fund'.* write the goal"):
            build_plan(self.session, self.plan_file)
        line.investment = "Example Bank"
        with self.assertRaisesRegex(ValueError, "unknown investment 'Example Bank'"):
            build_plan(self.session, self.plan_file)

    def test_saved_plan_can_be_shown_with_names(self):
        save_plan(self.session, build_plan(self.session, self.plan_file))

        plan = find_plan(self.session, "2030-01")
        self.assertEqual((plan.reserve_paise, plan.unallocated_paise), (20_000, 0))
        self.assertEqual(
            {line_name(self.session, line): line.amount_paise for line in plan.lines},
            {
                "Household": 650_000,
                "Entertainment": 280_000,
                "Rainy day fund": 50_000,
            },
        )
        self.assertIsNone(find_plan(self.session, "2030-02"))


if __name__ == "__main__":
    unittest.main()
