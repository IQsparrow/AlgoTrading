"""Alert channels. Each sends one message and raises AlertSendError on failure.

A channel's error text never contains a secret: it names the exception class and, for an HTTP
error, the status code. Transports are injectable so tests never touch the network.
"""

from __future__ import annotations

import json
import smtplib
import ssl
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Protocol

from app.core.config import Settings

TELEGRAM_LIMIT = 4000  # Telegram refuses messages over 4096 characters
SEND_TIMEOUT_SECONDS = 10.0
SUBJECT_PREFIX = "[Algo] "


class AlertSendError(Exception):
    """A channel could not deliver. The message is safe to log and to show."""


class AlertChannel(Protocol):
    @property
    def name(self) -> str: ...

    def send(self, subject: str, body: str) -> None: ...


def safe_reason(exc: BaseException) -> str:
    """The exception class, plus the HTTP status when there is one. Never the message."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTPError {exc.code}"
    return type(exc).__name__


PostJson = Callable[[str, dict[str, str], float], None]


def _post_json(url: str, payload: dict[str, str], timeout: float) -> None:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        response.read()


@dataclass(frozen=True)
class TelegramChannel:
    token: str
    chat_id: str
    post: PostJson = _post_json
    name: str = "telegram"

    def send(self, subject: str, body: str) -> None:
        text = f"{subject}\n{body}"[:TELEGRAM_LIMIT]
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        try:
            self.post(url, {"chat_id": self.chat_id, "text": text}, SEND_TIMEOUT_SECONDS)
        except Exception as exc:
            raise AlertSendError(f"telegram: {safe_reason(exc)}") from None


SmtpFactory = Callable[[str, int, float], smtplib.SMTP]


def _smtp_factory(host: str, port: int, timeout: float) -> smtplib.SMTP:
    if port == 465:
        return smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context())
    return smtplib.SMTP(host, port, timeout=timeout)


@dataclass(frozen=True)
class EmailChannel:
    host: str
    port: int
    username: str
    password: str
    sender: str
    recipients: tuple[str, ...]
    starttls: bool = True
    smtp: SmtpFactory = _smtp_factory
    name: str = "email"

    def send(self, subject: str, body: str) -> None:
        message = EmailMessage()
        message["Subject"] = f"{SUBJECT_PREFIX}{subject}"
        message["From"] = self.sender
        message["To"] = ", ".join(self.recipients)
        message.set_content(body)
        try:
            with self.smtp(self.host, self.port, SEND_TIMEOUT_SECONDS) as server:
                if self.starttls and self.port != 465:
                    server.starttls(context=ssl.create_default_context())
                if self.username:
                    server.login(self.username, self.password)
                server.send_message(message)
        except Exception as exc:
            raise AlertSendError(f"email: {safe_reason(exc)}") from None


def channels_from_settings(settings: Settings) -> list[AlertChannel]:
    """The channels whose settings are complete. An empty or partial block turns a channel off."""
    channels: list[AlertChannel] = []
    token = settings.telegram_bot_token.get_secret_value()
    if token and settings.telegram_chat_id:
        channels.append(TelegramChannel(token, settings.telegram_chat_id))
    recipients = tuple(a.strip() for a in settings.smtp_to.split(",") if a.strip())
    if settings.smtp_host and settings.smtp_from and recipients:
        channels.append(
            EmailChannel(
                host=settings.smtp_host,
                port=settings.smtp_port,
                username=settings.smtp_username,
                password=settings.smtp_password.get_secret_value(),
                sender=settings.smtp_from,
                recipients=recipients,
                starttls=settings.smtp_starttls,
            )
        )
    return channels
