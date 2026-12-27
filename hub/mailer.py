"""IONOS-Versand für den lokalen Hub. Keine Speicherung von Nachrichten oder Passwörtern."""
import base64
import mimetypes
import re
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

ACCOUNT = "enrico@trelawney-group.com"
GUIDE = Path(__file__).resolve().parents[1] / "Trelawney-Kurzanleitung.pdf"
LIMIT = 10 * 1024 * 1024


def allowed(handler, post=False):
    port = handler.server.server_port
    host = handler.headers.get("Host")
    if handler.client_address[0] != "127.0.0.1" or host not in (
        f"localhost:{port}", f"127.0.0.1:{port}"
    ):
        return False
    return not post or (
        handler.headers.get("Origin") == f"http://{host}"
        and handler.headers.get_content_type() == "application/json"
    )


def build_message(data):
    to = data["to"].strip()
    subject = data["subject"].strip()
    body = data["body"]
    if (len(to) > 254 or not re.fullmatch(r"[a-zA-Z0-9_+%-]+(?:\.[a-zA-Z0-9_+%-]+)*@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+", to)
            or not subject or len(subject) > 200 or not body.strip()
            or len(body) > 50000 or any(ord(c) < 32 for c in subject)):
        raise ValueError
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = ACCOUNT, to, subject
    msg.set_content(body)
    if data.get("attachment"):
        name = data["attachment"]["name"]
        if not re.fullmatch(r"[^/\\\x00-\x1f]{1,200}\.(pdf|csv|txt|md)", name, re.I):
            raise ValueError
        raw = base64.b64decode(data["attachment"]["content"], validate=True)
        if not 0 < len(raw) <= LIMIT:
            raise ValueError
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        main, sub = mime.split("/")
        msg.add_attachment(raw, maintype=main, subtype=sub, filename=name)
    return msg


def deliver(data):
    password = data["password"]
    if not isinstance(password, str) or not password:
        raise ValueError
    msg = build_message(data)
    try:
        with smtplib.SMTP_SSL("smtp.ionos.de", 465, timeout=25,
                              context=ssl.create_default_context()) as server:
            server.login(ACCOUNT, password)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        return False, "Anmeldung fehlgeschlagen. Prüfe dein IONOS-Postfachpasswort."
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPResponseException):
        return False, "IONOS hat die Anfrage abgelehnt. Prüfe Adresse und Anhang."
    except (OSError, UnicodeError):
        return False, "Versand unbestätigt. Prüfe vor einem erneuten Versuch den Posteingang."
    return True, "IONOS hat die Nachricht zum Versand angenommen."
