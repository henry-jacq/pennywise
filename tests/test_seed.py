import tempfile
import tomllib
import unittest
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from app.schemas import SeedData
from app.services.seed import load_seed_file

EXAMPLE_FILE = Path(__file__).parent.parent / "seed.example.toml"


def load_text(text: str) -> SeedData:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "seed.toml"
        path.write_text(text, encoding="utf-8")
        return load_seed_file(path)


class LoadSeedFileTest(unittest.TestCase):
    def test_example_file_fills_every_section(self) -> None:
        data = load_seed_file(EXAMPLE_FILE)

        for section in SeedData.model_fields:
            with self.subTest(section=section):
                self.assertTrue(getattr(data, section))

    def test_amounts_become_paise_and_dates_are_parsed(self) -> None:
        music = load_seed_file(EXAMPLE_FILE).subscriptions[0]

        self.assertEqual(music.amount, 9950)
        self.assertEqual(music.anchor_date, date(2026, 1, 1))

    def test_reserve_starts_with_an_amount_on_a_day(self) -> None:
        reserve = load_seed_file(EXAMPLE_FILE).reserve

        self.assertEqual((reserve.amount, reserve.date), (200_000, date(2026, 1, 1)))

    def test_envelopes_are_explained(self) -> None:
        with self.assertRaisesRegex(ValidationError, r"replaced by one reserve.*\[reserve\]"):
            load_text('[[envelopes]]\nname = "Repairs"\ncategory = "Household"')

    def test_empty_file_is_valid(self) -> None:
        self.assertEqual(load_text(""), SeedData())

    def test_float_amount_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "opening_balance"):
            load_text('[[accounts]]\nname = "Example Bank"\nopening_balance = 99.5')

    def test_unknown_section_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "acounts"):
            load_text('[[acounts]]\nname = "Example Bank"')

    def test_undefined_account_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "Missing Bank"):
            load_text(
                '[[income_sources]]\nname = "Pay"\nkind = "salary"\n'
                'account = "Missing Bank"\nexpected_amount = 100'
            )

    def test_malformed_toml_is_rejected(self) -> None:
        with self.assertRaises(tomllib.TOMLDecodeError):
            load_text("[[accounts]")

    def test_missing_file_is_reported(self) -> None:
        with self.assertRaises(FileNotFoundError):
            load_seed_file(Path(__file__).parent / "no_such_file.toml")


if __name__ == "__main__":
    unittest.main()
