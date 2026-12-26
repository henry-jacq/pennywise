"""Runs build_plan() against Postgres. Set TEST_DATABASE_URL to an empty, disposable database."""

import os
import unittest
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema

from app.models import SCHEMA, Base
from app.services.planning import build_plan, load_plan_file
from app.services.seed import load_seed_file, seed

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
ROOT = Path(__file__).parent.parent


@unittest.skipUnless(TEST_DATABASE_URL, "TEST_DATABASE_URL is not set")
class BuildPlanDatabaseTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine(TEST_DATABASE_URL)
        self.addCleanup(engine.dispose)
        connection = engine.connect()
        self.addCleanup(connection.close)  # closing rolls everything back
        connection.execute(CreateSchema(SCHEMA, if_not_exists=True))
        Base.metadata.create_all(connection)
        self.session = Session(connection)
        self.addCleanup(self.session.close)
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
