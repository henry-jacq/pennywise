import os
import smtplib
import ssl
import unittest
from unittest.mock import patch

from typer.testing import CliRunner

# Set before importing main, so these tests can never reach a real database.
os.environ["DATABASE_URL"] = "postgresql+psycopg://nobody@127.0.0.1:1/unused"

from app.core.config import MailSettings, mail_settings
from app.core.mail import build_message, send_message
from main import cli

SETTINGS = MailSettings(
    host="mail.example.com", user="me@example.com", password="secret", to="you@example.com"
)
ENVIRONMENT = {"MAIL_USER": "me@example.com", "MAIL_PASSWORD": "secret"}


class MailSettingsTest(unittest.TestCase):
    def test_defaults_to_gmail_and_to_yourself(self):
        with patch.dict(os.environ, ENVIRONMENT, clear=True):
            settings = mail_settings()

        self.assertEqual(settings.host, "smtp.gmail.com")
        self.assertEqual(settings.to, "me@example.com")

    def test_can_go_to_other_people(self):
        others = "you@example.com, partner@example.org"
        with patch.dict(os.environ, {**ENVIRONMENT, "MAIL_TO": others}, clear=True):
            message = build_message(mail_settings(), "Hello", "text")

        self.assertEqual(message["From"], "me@example.com")
        self.assertEqual(
            [address.addr_spec for address in message["To"].addresses],
            ["you@example.com", "partner@example.org"],
        )

    def test_missing_password_is_reported(self):
        with patch.dict(os.environ, {"MAIL_USER": "me@example.com"}, clear=True):
            with self.assertRaisesRegex(ValueError, "MAIL_PASSWORD"):
                mail_settings()

    def test_password_is_not_shown(self):
        self.assertNotIn("secret", repr(SETTINGS))


class BuildMessageTest(unittest.TestCase):
    def test_has_a_plain_and_an_aligned_version(self):
        message = build_message(SETTINGS, "Hello", "Food & <drink>  ₹10.00")

        plain = message.get_body(("plain",)).get_content()
        html = message.get_body(("html",)).get_content()
        self.assertEqual(message["To"], "you@example.com")
        self.assertEqual(plain, "Food & <drink>  ₹10.00\n")
        self.assertEqual(html, "<pre>Food &amp; &lt;drink&gt;  ₹10.00</pre>\n")

    def test_subject_cannot_add_headers(self):
        with self.assertRaises(ValueError):
            build_message(SETTINGS, "Hello\nBcc: other@example.com", "text")


@patch("app.core.mail.smtplib.SMTP_SSL")
class SendMessageTest(unittest.TestCase):
    def setUp(self):
        self.message = build_message(SETTINGS, "Hello", "text")

    def test_logs_in_and_sends_over_a_checked_connection(self, smtp):
        send_message(SETTINGS, self.message)

        server = smtp.return_value.__enter__.return_value
        server.login.assert_called_once_with("me@example.com", "secret")
        server.send_message.assert_called_once_with(self.message)
        self.assertEqual(smtp.call_args.args, ("mail.example.com",))
        self.assertEqual(smtp.call_args.kwargs["context"].verify_mode, ssl.CERT_REQUIRED)

    def test_refused_login_mentions_the_app_password(self, smtp):
        server = smtp.return_value.__enter__.return_value
        refusals = [
            smtplib.SMTPAuthenticationError(535, b"no"),
            smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),  # Gmail
        ]
        for refusal in refusals:
            with self.subTest(refusal=refusal):
                server.login.side_effect = refusal
                with self.assertRaisesRegex(ValueError, "app password"):
                    send_message(SETTINGS, self.message)

    def test_disconnect_after_login_does_not_blame_the_password(self, smtp):
        server = smtp.return_value.__enter__.return_value
        server.send_message.side_effect = smtplib.SMTPServerDisconnected("closed")

        with self.assertRaisesRegex(ValueError, "not sent: closed"):
            send_message(SETTINGS, self.message)

    def test_connection_problem_is_reported(self, smtp):
        smtp.side_effect = TimeoutError("timed out")

        with self.assertRaisesRegex(ValueError, "not sent: timed out"):
            send_message(SETTINGS, self.message)


@patch("app.commands.mail.send_message")
class MailSendCommandTest(unittest.TestCase):
    def test_sends_the_piped_text(self, send):
        with patch.dict(os.environ, ENVIRONMENT, clear=True):
            result = CliRunner().invoke(cli, ["mail", "send", "Goals"], input="Fund: 10%\n")

        self.assertEqual(result.exit_code, 0, result.output)
        message = send.call_args.args[1]
        self.assertEqual(message["Subject"], "Pennywise: Goals")
        self.assertIn("Fund: 10%", message.get_body(("plain",)).get_content())

    def test_empty_text_is_not_sent(self, send):
        result = CliRunner().invoke(cli, ["mail", "send", "Goals"], input="\n")

        self.assertEqual(result.exit_code, 1)
        self.assertIn("no text to send", result.output)
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
