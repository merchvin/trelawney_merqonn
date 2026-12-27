import base64
import smtplib
import unittest
from unittest.mock import Mock, patch
from email.message import Message

from hub import mailer


class MailTests(unittest.TestCase):
    def setUp(self):
        self.data = dict(to=mailer.ACCOUNT, password="test", subject="Grüße", body="Hallo")

    @patch.object(mailer.smtplib, "SMTP_SSL")
    def test_delivery(self, smtp):
        raw = mailer.GUIDE.read_bytes() if mailer.GUIDE.exists() else b"%PDF-1.4"
        self.data["attachment"] = dict(name="Test.pdf", content=base64.b64encode(raw).decode())
        self.assertTrue(mailer.deliver(self.data)[0])
        server = smtp.return_value.__enter__.return_value
        server.login.assert_called_once_with(mailer.ACCOUNT, "test")
        msg = server.send_message.call_args.args[0]
        self.assertEqual(next(msg.iter_attachments()).get_payload(decode=True), raw)
        self.assertEqual(msg["To"], mailer.ACCOUNT)
        self.assertEqual(msg["From"], mailer.ACCOUNT)

    @patch.object(mailer.smtplib, "SMTP_SSL")
    def test_reject(self, smtp):
        for item in [dict(to="a@test.de,b@test.de"), dict(subject="Titel\nBcc: other@test.de"),
                     dict(attachment=dict(name="../a.pdf", content="abcd")),
                     dict(attachment=dict(name="a.csv", content="!")), dict(password="")]:
            with self.assertRaises(ValueError):
                mailer.deliver(self.data | item)
        smtp.assert_not_called()

    @patch.object(mailer.smtplib, "SMTP_SSL")
    def test_failure(self, smtp):
        server = smtp.return_value.__enter__.return_value
        server.login.side_effect = smtplib.SMTPAuthenticationError(535, b"private")
        ok, message = mailer.deliver(self.data)
        self.assertFalse(ok)
        self.assertNotIn("private", message)
        server.send_message.assert_not_called()

    def test_local_only(self):
        request = Mock(headers=Message(), client_address=("127.0.0.1", 1234))
        request.server.server_port = 8000
        request.headers["Host"] = "localhost:8000"
        request.headers["Content-Type"] = "application/json"
        request.headers["Origin"] = "https://example.com"
        self.assertFalse(mailer.allowed(request, True))
        request.headers.replace_header("Origin", "http://localhost:8000")
        self.assertTrue(mailer.allowed(request, True))
        request.client_address = ("192.168.1.1", 1234)
        self.assertFalse(mailer.allowed(request, True))
