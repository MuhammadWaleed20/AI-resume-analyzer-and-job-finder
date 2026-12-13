"""Local-only SMTP sender with CV attachment. Disabled automatically in PUBLIC_MODE."""

from __future__ import annotations

import mimetypes
import smtplib
from email.message import EmailMessage
from email.utils import formataddr


class PublicModeSMTPDisabledError(PermissionError):
    """Raised when server-side SMTP is called while PUBLIC_MODE=true."""


def ensure_local_smtp_allowed(public_mode: bool) -> None:
    if public_mode:
        raise PublicModeSMTPDisabledError(
            "Server-side SMTP is disabled on the public deployment for your security. "
            "Use 'Open in Gmail' or 'Open in Outlook' and attach your CV directly."
        )


def test_smtp_connection(
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    public_mode: bool = False,
) -> dict[str, str]:
    ensure_local_smtp_allowed(public_mode)
    host = smtp_host.strip()
    port = int(smtp_port or 587)
    user = smtp_user.strip()
    password = smtp_password.strip()

    if not host or not user or not password:
        raise ValueError("Please enter your email address, app password, and host.")

    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=15) as server:
            server.login(user, password)
    else:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(user, password)

    return {"status": "ok", "message": f"Connected to {host} as {user}"}


def send_application_email(
    to_email: str,
    subject: str,
    body: str,
    cv_bytes: bytes | None,
    cv_filename: str,
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    sender_name: str = "",
    public_mode: bool = False,
) -> dict[str, str]:
    ensure_local_smtp_allowed(public_mode)
    host = smtp_host.strip()
    port = int(smtp_port or 587)
    user = smtp_user.strip()
    password = smtp_password.strip()
    name = sender_name.strip()

    if not user or not password or not host:
        raise RuntimeError("Please connect your email first.")
    if not to_email or "@" not in to_email:
        raise ValueError("Please enter a valid recipient email address.")

    msg = EmailMessage()
    msg["From"] = formataddr((name, user)) if name else user
    msg["To"] = to_email.strip()
    msg["Subject"] = subject.strip()
    msg.set_content(body.strip())

    if cv_bytes:
        ctype, _ = mimetypes.guess_type(cv_filename)
        maintype, subtype = (ctype.split("/", 1) if ctype and "/" in ctype else ("application", "octet-stream"))
        msg.add_attachment(cv_bytes, maintype=maintype, subtype=subtype, filename=cv_filename)

    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=25) as server:
            server.login(user, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=25) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(user, password)
            server.send_message(msg)

    return {"status": "sent", "to": to_email.strip(), "from": user, "attachment": cv_filename if cv_bytes else "none"}
