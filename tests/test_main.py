import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy.exc import ProgrammingError
from typer.testing import CliRunner

# Set before importing main, so these tests can never reach a real database.
os.environ["DATABASE_URL"] = "postgresql+psycopg://nobody@127.0.0.1:1/unused"

from main import cli


def seed_with(text: str):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "seed.toml"
        path.write_text(text, encoding="utf-8")
        return CliRunner().invoke(cli, ["db", "seed", str(path)])


class SeedCommandTest(unittest.TestCase):
    def test_invalid_value_names_the_field(self):
        result = seed_with('[[accounts]]\nname = ""')

        self.assertEqual(result.exit_code, 1)
        self.assertIn("accounts.0.name", result.output)

    def test_malformed_file_is_reported(self):
        result = seed_with("[[accounts]")

        self.assertEqual(result.exit_code, 1)
        self.assertIn("not valid TOML", result.output)

    def test_problem_across_the_file_is_reported(self):
        account = '[[accounts]]\nname = "Example Bank"\n'

        result = seed_with(account * 2)

        self.assertEqual(result.exit_code, 1)
        self.assertIn("Value error, duplicate name", result.output)

    def test_missing_file_is_reported(self):
        result = CliRunner().invoke(cli, ["db", "seed", "no_such_file.toml"])

        self.assertEqual(result.exit_code, 2)


class PayCommandTest(unittest.TestCase):
    def test_bad_input_is_rejected(self):
        cases = [
            (["--amount", "1.234"], "invalid amount"),
            (["--amount", "0"], "more than zero"),
            (["--on", "2999-01-01"], "in the future"),
        ]
        for options, message in cases:
            with self.subTest(options=options):
                result = CliRunner().invoke(cli, ["subs", "pay", "Magazine", *options])
                self.assertEqual(result.exit_code, 2)
                self.assertIn(message, result.output)


class TransactionCommandTest(unittest.TestCase):
    def test_bad_input_is_rejected(self):
        cases = [
            (["100"], "exactly one"),
            (["100", "--category", "A", "--income", "B"], "exactly one"),
            (["0", "--category", "A"], "greater than 0"),
            (["1.234", "--category", "A"], "invalid amount"),
            (["100", "--income", "A", "--months", "3"], "only spending on a category"),
            (["100", "--category", "A", "--months", "1"], "spread_months"),
            (["100", "--income", "A", "--from-reserve"], "only pays for a whole expense"),
            (["100", "--category", "A", "--months", "3", "--from-reserve"], "only pays for"),
        ]
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                result = CliRunner().invoke(cli, ["tx", "add", *arguments])
                self.assertEqual(result.exit_code, 1)
                self.assertIn(message, result.output)


class SubscriptionCommandTest(unittest.TestCase):
    def test_a_new_one_has_one_purpose(self):
        for options in ([], ["--category", "A", "--invest", "B"]):
            with self.subTest(options=options):
                result = CliRunner().invoke(cli, ["subs", "add", "Gym", "100", *options])
                self.assertEqual(result.exit_code, 1)
                self.assertIn("give one of --category or --invest", result.output)

    def test_bad_input_is_rejected(self):
        cases = [
            (["0"], "more than zero"),
            (["1.234"], "invalid amount"),
            (["100", "--every", "0"], "--every"),
            (["100", "--every", "121"], "--every"),
            (["100", "--first", "tomorrow"], "--first"),
        ]
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                command = ["subs", "add", "Gym", *arguments, "--category", "A"]
                result = CliRunner().invoke(cli, command)
                self.assertEqual(result.exit_code, 2)
                self.assertIn(message, result.output)


class InvestCommandTest(unittest.TestCase):
    def test_bad_name_is_rejected(self):
        for name in ("", " ", "A" * 51):
            with self.subTest(name=name):
                result = CliRunner().invoke(cli, ["invest", "add", name])
                self.assertEqual(result.exit_code, 1)
                self.assertIn("name: ", result.output)


class ReserveCommandTest(unittest.TestCase):
    def test_money_goes_to_one_target(self):
        for options in ([], ["--account", "A"], ["--goal", "A", "--invest", "B"]):
            with self.subTest(options=options):
                result = CliRunner().invoke(cli, ["reserve", "give", "500", *options])
                self.assertEqual(result.exit_code, 1)
                self.assertIn("give one of --goal or --invest", result.output)

    def test_bad_input_is_rejected(self):
        cases = [
            (["give", "0", "--goal", "A"], "more than zero"),
            (["give", "--goal", "A"], "AMOUNT"),
            (["set", "-5", "--note", "A"], "-5"),
            (["set", "1.234", "--note", "A"], "invalid amount"),
            (["set", "5", "--note", "A", "--on", "2999-01-01"], "in the future"),
            (["undo", "last"], "valid integer"),
        ]
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                result = CliRunner().invoke(cli, ["reserve", *arguments])
                self.assertEqual(result.exit_code, 2)
                self.assertIn(message, result.output)

    def test_old_commands_are_gone(self):
        for command in ("envelope", "assign"):
            with self.subTest(command=command):
                self.assertEqual(CliRunner().invoke(cli, [command]).exit_code, 2)


class EditCommandTest(unittest.TestCase):
    def test_edit_needs_a_change(self):
        for group in ("account", "category", "goal", "income"):
            with self.subTest(group=group):
                result = CliRunner().invoke(cli, [group, "edit", "Something"])
                self.assertEqual(result.exit_code, 1)
                self.assertIn("give at least one thing to change", result.output)


class GoalCommandTest(unittest.TestCase):
    def test_link_is_set_or_removed_not_both(self):
        result = CliRunner().invoke(cli, ["goal", "edit", "A", "--account", "B", "--unlink"])

        self.assertEqual(result.exit_code, 1)
        self.assertIn("one of --account or --unlink", result.output)


class WebCommandTest(unittest.TestCase):
    def test_missing_install_is_explained(self):
        with patch("app.commands.web.find_spec", return_value=None):
            result = CliRunner().invoke(cli, ["web"])

        self.assertEqual(result.exit_code, 1)
        self.assertIn('pip install -e ".[web]"', result.output)

    def test_page_stays_on_this_computer(self):
        with (
            patch("app.commands.web.find_spec", return_value=True),
            patch("app.commands.web.subprocess.run") as run,
        ):
            CliRunner().invoke(cli, ["web", "--port", "9000"])

        [command] = run.call_args.args
        self.assertIn("--server.address=127.0.0.1", command)
        self.assertIn("--browser.gatherUsageStats=false", command)
        self.assertIn("--server.port=9000", command)


class OutOfDateTest(unittest.TestCase):
    def run_failing_command(self, needs_update: bool):
        missing = ProgrammingError("SELECT note", {}, Exception("column does not exist"))
        with (
            patch("app.commands.goal.SessionLocal", side_effect=missing),
            patch("app.cli.problems.needs_update", return_value=needs_update),
        ):
            return CliRunner().invoke(cli, ["goal", "list"])

    def test_old_tables_say_what_to_run(self):
        result = self.run_failing_command(needs_update=True)

        self.assertEqual(result.exit_code, 1)
        self.assertEqual(result.output, "Your database needs an update. Run: pennywise db init\n")

    def test_other_database_errors_are_not_hidden(self):
        result = self.run_failing_command(needs_update=False)

        self.assertIsInstance(result.exception, ProgrammingError)


class TagCommandTest(unittest.TestCase):
    def test_tag_must_be_one_word(self):
        result = CliRunner().invoke(cli, ["tag", "add", "1", "goa trip"])

        self.assertEqual(result.exit_code, 1)
        self.assertIn("tags.0", result.output)


class IncomeCommandTest(unittest.TestCase):
    def test_edit_needs_a_change(self):
        result = CliRunner().invoke(cli, ["income", "edit", "Salary"])

        self.assertEqual(result.exit_code, 1)
        self.assertIn("give at least one thing to change", result.output)

    def test_bad_amount_is_rejected(self):
        for amount in ("0", "1.234"):
            with self.subTest(amount=amount):
                result = CliRunner().invoke(cli, ["income", "edit", "Salary", "--amount", amount])
                self.assertEqual(result.exit_code, 2)


class MonthArgumentTest(unittest.TestCase):
    def test_bad_month_is_rejected(self):
        for arguments in (["close", "2030-13"], ["tx", "list", "January"], ["plan", "show", "x"]):
            with self.subTest(arguments=arguments):
                result = CliRunner().invoke(cli, arguments)
                self.assertEqual(result.exit_code, 2)
                self.assertIn("YYYY-MM", result.output)


if __name__ == "__main__":
    unittest.main()
