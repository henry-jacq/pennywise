import os
import unittest
from unittest.mock import patch

import typer
from typer.testing import CliRunner

# Set before importing main, so these tests can never reach a real database.
os.environ["DATABASE_URL"] = "postgresql+psycopg://nobody@127.0.0.1:1/unused"

from main import cli

SYNCING = {"SYNC_FOLDER": "/unused"}
MAIL = {"MAIL_USER": "me@example.com", "MAIL_PASSWORD": "secret"}


@patch("app.commands.mail.send_message")
@patch("app.cli.autosync.sync_now")
class AutosyncTest(unittest.TestCase):
    def run_mail(self, environment: dict[str, str]):
        with patch.dict(os.environ, {**MAIL, **environment}, clear=True):
            return CliRunner().invoke(cli, ["mail", "send", "Goals"], input="text")

    def test_nothing_syncs_without_a_folder(self, sync_now, send):
        self.run_mail({})

        sync_now.assert_not_called()

    def test_email_is_sent_once_even_when_the_sync_fails(self, sync_now, send):
        sync_now.side_effect = typer.Exit(code=1)
        result = self.run_mail(SYNCING)

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Not synced", result.output)
        send.assert_called_once()

    def test_other_commands_stop_when_the_sync_fails(self, sync_now, send):
        sync_now.side_effect = typer.Exit(code=1)
        with patch.dict(os.environ, SYNCING, clear=True):
            result = CliRunner().invoke(cli, ["subs", "list"])

        self.assertEqual(result.exit_code, 1)
        sync_now.assert_called_once()


if __name__ == "__main__":
    unittest.main()
