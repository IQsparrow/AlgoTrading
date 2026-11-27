"""Telegram Bot API reader (D107, docs/27): reads the chats the user's own bot was added to.

Plain HTTPS with the standard library. The transport is injectable so tests never touch the
network. The token is part of the Bot API URL, so the URL is never logged and never put in an
error: an error names the HTTP status and Telegram's own code, nothing else.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.brokers.contract import FieldSpec
from app.telegram import registry
from app.telegram.contract import (
    Credentials,
    IncomingMessage,
    ReaderDescriptor,
    ReaderError,
    ReaderIdentity,
    ReadResult,
)

API_BASE = "https://api.telegram.org"
TIMEOUT_SECONDS = 10.0
BATCH_LIMIT = 100  # the Bot API's own maximum per call
TOKEN_PATTERN = re.compile(r"^(\d{3,20}):[A-Za-z0-9_-]{20,100}$")
UPDATE_KINDS = ("message", "edited_message", "channel_post", "edited_channel_post")
MAX_TEXT = 4096  # Telegram's own message limit; longer input is cut, never trusted
MAX_TITLE = 120

# (url, JSON payload, timeout) -> (HTTP status, decoded JSON body or {})
PostJson = Callable[[str, dict[str, Any], float], tuple[int, dict[str, Any]]]

DESCRIPTOR = ReaderDescriptor(
    id="bot_api",
    name="Telegram bot",
    fields=(
        FieldSpec(
            "bot_token",
            "Bot token",
            secret=True,
            help="From @BotFather after /newbot. Looks like 123456789:AA...",
        ),
    ),
    reads=(
        "Groups and channels you added the bot to. It cannot read a channel you only follow."
    ),
    docs_url="https://core.telegram.org/bots/api#getupdates",
    notes=(
        "In a group, turn the bot's privacy mode off in BotFather (/setprivacy) or it sees only "
        "commands. In a channel, add the bot as an administrator. Only this app may read the "
        "bot's updates, and no webhook may be set on it."
    ),
)


def _post_json(url: str, payload: dict[str, Any], timeout: float) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), _decode(response.read())
    except urllib.error.HTTPError as exc:
        return int(exc.code), _decode(exc.read())


def _decode(raw: bytes) -> dict[str, Any]:
    try:
        body = json.loads(raw)
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _as_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _message(kind: str, raw: Any) -> IncomingMessage | None:
    """One Bot API message object as an IncomingMessage, or None when it is not usable."""
    if not isinstance(raw, dict) or not isinstance(raw.get("chat"), dict):
        return None
    chat = raw["chat"]
    chat_id, message_id = _as_int(chat.get("id")), _as_int(raw.get("message_id"))
    if chat_id is None or message_id is None:
        return None
    text = raw.get("text")
    if not isinstance(text, str):
        text = raw.get("caption")
    edited = kind.startswith("edited_")
    stamp = _as_int(raw.get("edit_date")) if edited else _as_int(raw.get("date"))
    title = chat.get("title") or chat.get("username") or chat.get("first_name") or ""
    forwarded = any(
        key in raw
        for key in ("forward_origin", "forward_from", "forward_from_chat", "forward_date")
    ) or raw.get("is_automatic_forward") is True
    return IncomingMessage(
        chat_id=chat_id,
        message_id=message_id,
        text=text[:MAX_TEXT] if isinstance(text, str) else "",
        sent_at=None if stamp is None else datetime.fromtimestamp(stamp, UTC),
        edited=edited,
        edit_version=(stamp or 1) if edited else 0,
        forwarded=forwarded,
        chat_title=str(title)[:MAX_TITLE],
        chat_kind=str(chat.get("type") or "")[:16],
    )


@dataclass
class BotApiReader:
    post: PostJson = _post_json
    descriptor: ReaderDescriptor = DESCRIPTOR

    def validate(self, credentials: Credentials) -> list[str]:
        token = credentials.get("bot_token")
        if not token:
            return ["Bot token is required"]
        if TOKEN_PATTERN.match(token) is None:
            return ["Bot token does not look like a BotFather token (digits, a colon, a key)"]
        return []

    def account_key(self, credentials: Credentials) -> str:
        return "bot:" + credentials.get("bot_token").split(":", 1)[0]

    def _call(self, credentials: Credentials, method: str, payload: dict[str, Any]) -> Any:
        url = f"{API_BASE}/bot{credentials.get('bot_token')}/{method}"
        try:
            status, body = self.post(url, payload, TIMEOUT_SECONDS)
        except Exception as exc:  # the text of a transport error can hold the URL: class only
            reason = f"Telegram unreachable ({type(exc).__name__})"
            raise ReaderError("unavailable", reason) from None
        if status == 200 and body.get("ok") is True:
            return body.get("result")
        code = _as_int(body.get("error_code")) or status
        if code in (401, 404):  # a wrong token answers 401; a malformed one 404
            raise ReaderError("unauthorized", "Telegram refused the bot token")
        if code == 409:
            raise ReaderError(
                "conflict",
                "Another program is reading this bot's updates, or a webhook is set on it",
            )
        if code == 429:
            params = body.get("parameters")
            wait = _as_int(params.get("retry_after")) if isinstance(params, dict) else None
            raise ReaderError("rate_limited", "Telegram asked the reader to slow down", wait)
        raise ReaderError("unavailable", f"Telegram answered with status {code}")

    def identify(self, credentials: Credentials) -> ReaderIdentity:
        me = self._call(credentials, "getMe", {})
        name = ""
        if isinstance(me, dict):
            name = str(me.get("username") or me.get("first_name") or "")[:64]
        return ReaderIdentity(self.account_key(credentials), name)

    def read(self, credentials: Credentials, cursor: str) -> ReadResult:
        payload: dict[str, Any] = {
            "limit": BATCH_LIMIT,
            "timeout": 0,
            "allowed_updates": list(UPDATE_KINDS),
        }
        offset = int(cursor) if cursor.isdigit() else 0
        if offset:
            payload["offset"] = offset
        updates = self._call(credentials, "getUpdates", payload)
        messages: list[IncomingMessage] = []
        for update in updates if isinstance(updates, list) else []:
            if not isinstance(update, dict):
                continue
            update_id = _as_int(update.get("update_id"))
            if update_id is None:
                continue
            offset = max(offset, update_id + 1)
            for kind in UPDATE_KINDS:
                message = _message(kind, update.get(kind))
                if message is not None:
                    messages.append(message)
        return ReadResult(tuple(messages), str(offset) if offset else "")


registry.register(BotApiReader())
