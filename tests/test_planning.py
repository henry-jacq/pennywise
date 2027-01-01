import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from app.models import PlanTargetType
from app.schemas import PlanFile
from app.services.planning import load_plan_file

EXAMPLE_FILE = Path(__file__).parent.parent / "plan.example.yaml"


def load_text(text: str) -> PlanFile:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "plan.yaml"
        path.write_text(text, encoding="utf-8")
        return load_plan_file(path)


class LoadPlanFileTest(unittest.TestCase):
    def test_example_file_is_valid(self):
        plan = load_plan_file(EXAMPLE_FILE)

        self.assertEqual(plan.month, "2030-01")
        self.assertEqual(plan.lines[0].target, (PlanTargetType.category, "Household"))
        self.assertEqual(plan.lines[0].amount, 650_000)
        self.assertEqual(plan.reserve, 20_000)

    def test_a_line_names_its_target(self):
        cases = [
            ("category", PlanTargetType.category),
            ("goal", PlanTargetType.goal),
            ("investment", PlanTargetType.investment),
        ]
        for name, target_type in cases:
            with self.subTest(name=name):
                plan = load_text(f"month: 2030-01\nlines: [{{{name}: A, amount: 5}}]")

                self.assertEqual(plan.lines[0].target, (target_type, "A"))
                self.assertEqual(plan.reserve, 0)

    def test_bad_files_are_rejected(self):
        cases = [
            ("", "valid dictionary"),
            ("month: 2030-13\nlines: []", "month"),
            ("month: 2030-01\nlines: [{amount: 5}]", "exactly one"),
            ("month: 2030-01\nlines: [{category: A, goal: B, amount: 5}]", "exactly one"),
            ("month: 2030-01\nlines: [{category: A, investment: B, amount: 5}]", "exactly one"),
            ("month: 2030-01\nlines: [{category: A, amount: 9.5}]", "not a float"),
            ("month: 2030-01\nreserve: -1\nlines: []", "reserve"),
            ("month: 2030-01\nlines: [{envelope: A, amount: 5}]", "replaced by one reserve"),
        ]
        for text, message in cases:
            with self.subTest(text=text), self.assertRaisesRegex(ValidationError, message):
                load_text(text)


if __name__ == "__main__":
    unittest.main()
