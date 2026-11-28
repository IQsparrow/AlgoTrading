"""The user's own login to their Telegram account, in steps (D110, docs/27 section 9).

1. `start`: the user gives the API id, API hash and phone number. Telegram is asked to send a
   login code to the user's Telegram app. The app never reads that code from anywhere.
2. `submit_code`: the user types the code.
3. `submit_password`: only when the account has two-step verification. The password is handed
   to the client for that one call. It is not stored, not logged and not returned.

Between the steps the half-finished login is kept in this process's memory only, encrypted
(Fernet, CREDENTIALS_KEY), for at most five minutes. It is gone after a restart, after three
wrong tries, when it expires and when the login ends. The finished session is stored only in
the connection's encrypted values, and is never part of any answer.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy.orm import Session

from app.brokers import crypto
from app.core.config import get_settings
from app.core.errors import AppError, ValidationError
from app.core.time import as_utc, now_utc
from app.db.models import User
from app.telegram import registry, service
from app.telegram.service import TelegramUnavailable, TelegramWait
from app.telegram.user_account import READER_ID, UserAccountReader
from app.telegram.user_client import (
    ApiKeys,
    ClientError,
    PasswordNeeded,
    ReadOnlyTelegram,
    SignedIn,
)

PENDING_SECONDS = 300  # a half-finished login lives this long
MAX_TRIES = 3  # wrong codes, or wrong passwords, before the login is thrown away
START_GAP_SECONDS = 60  # between two code requests of one user
UNKNOWN_WAIT_SECONDS = 900  # when Telegram says "too many tries" without a number
MAX_PASSWORD = 256

CODE, PASSWORD = "code", "password"
API_HASH_PATTERN = re.compile(r"^[0-9a-fA-F]{32}$")
PHONE_PATTERN = re.compile(r"^\+[1-9][0-9]{6,14}$")
CODE_PATTERN = re.compile(r"^[0-9]{4,8}$")
START_AGAIN = "There is no login waiting, or it expired. Start the login again."


class UserReaderOff(AppError):
    code = "TELEGRAM_USER_READER_OFF"
    http_status = 409

    def __init__(self) -> None:
        super().__init__(service.READER_OFF)


@dataclass
class _Pending:
    expires_at: datetime
    step: str
    tries: int
    sealed: str  # api id, api hash, phone, session and code hash, encrypted


_pending: dict[str, _Pending] = {}  # user id -> the half-finished login
_not_before: dict[str, datetime] = {}  # user id -> earliest next code request
_guard = threading.Lock()


def _client() -> ReadOnlyTelegram:
    return cast(UserAccountReader, registry.get(READER_ID)).client


def _require_on() -> None:
    if not get_settings().telegram_user_reader_enabled:
        raise UserReaderOff()


def _seal(values: dict[str, str]) -> str:
    return crypto.encrypt(get_settings(), values)


def _drop(user_id: str) -> None:
    with _guard:
        _pending.pop(user_id, None)


def _waiting(user_id: str, now: datetime) -> _Pending | None:
    """The user's half-finished login, or None. Expired ones (anyone's) are removed first."""
    with _guard:
        for key in [k for k, p in _pending.items() if now >= p.expires_at]:
            del _pending[key]
        for key in [k for k, at in _not_before.items() if now >= at]:
            del _not_before[key]
        return _pending.get(user_id)


def _open(user: User, step: str, now: datetime) -> tuple[_Pending, dict[str, str]]:
    pending = _waiting(user.id, now)
    if pending is None:
        raise ValidationError(START_AGAIN)
    if pending.step != step:
        raise ValidationError(
            "Telegram is waiting for the two-step password, not a code."
            if pending.step == PASSWORD
            else "Telegram is waiting for the login code first."
        )
    try:
        return pending, crypto.decrypt(get_settings(), pending.sealed)
    except crypto.CredentialsUnreadable:
        _drop(user.id)
        raise ValidationError(START_AGAIN) from None


def _refused(user: User, error: ClientError, now: datetime) -> AppError:
    """A client refusal as an API error. The text is fixed: it never holds what the user typed."""
    if error.kind == "flood_wait":
        seconds = error.seconds or UNKNOWN_WAIT_SECONDS
        with _guard:
            _not_before[user.id] = now + timedelta(seconds=seconds)
        _drop(user.id)
        return TelegramWait(
            seconds,
            f"Telegram asked to wait before another login try. Try again in {seconds} seconds, "
            "not sooner.",
        )
    if error.kind == "phone_invalid":
        return ValidationError(
            "Telegram did not accept the phone number. Write it with the country code; the "
            "number must already have a Telegram account that is not banned."
        )
    if error.kind == "api_invalid":
        return ValidationError("Telegram did not accept the API id and API hash.")
    if error.kind == "unauthorized":
        _drop(user.id)
        return ValidationError("Telegram refused this login. Start the login again.")
    if error.kind == "busy":
        return TelegramUnavailable("Another Telegram request is still running. Try again.")
    return TelegramUnavailable(f"Telegram could not be reached ({error.detail or error.kind}).")


def status(user: User) -> dict[str, Any]:
    """Where the user's login stands. Never any value the user typed."""
    now = now_utc()
    pending = _waiting(user.id, now)
    with _guard:
        hold = _not_before.get(user.id)
    return {
        "enabled": get_settings().telegram_user_reader_enabled,
        "pending": pending is not None,
        "step": None if pending is None else pending.step,
        "expires_in_seconds": (
            0 if pending is None else max(int((pending.expires_at - now).total_seconds()), 0)
        ),
        "tries_left": 0 if pending is None else MAX_TRIES - pending.tries,
        "next_code_request_in_seconds": (
            0 if hold is None else max(int((hold - now).total_seconds()) + 1, 0)
        ),
    }


def start(db: Session, user: User, *, api_id: str, api_hash: str, phone: str) -> dict[str, Any]:
    """Step 1: ask Telegram to send a login code to the user's own Telegram app."""
    _require_on()
    api_id, api_hash = api_id.strip(), api_hash.strip()
    phone = re.sub(r"[\s()-]", "", phone)
    problems = []
    if not api_id.isdigit() or len(api_id) > 12 or int(api_id) <= 0:
        problems.append("API id is a number from my.telegram.org")
    if API_HASH_PATTERN.match(api_hash) is None:
        problems.append("API hash is 32 letters and digits from my.telegram.org")
    if PHONE_PATTERN.match(phone) is None:
        problems.append("Phone number starts with + and the country code, digits only")
    if problems:
        raise ValidationError("; ".join(problems), {"problems": problems})
    now = now_utc()
    _waiting(user.id, now)
    current = service.get_connection(db, user)
    if current is not None and current.reader_id == READER_ID and current.retry_at is not None:
        left = int((as_utc(current.retry_at) - now).total_seconds()) + 1
        if left > 0:  # a new login is no way around a wait Telegram asked for
            raise TelegramWait(left)
    with _guard:
        hold = _not_before.get(user.id)
    if hold is not None and now < hold:
        raise TelegramWait(
            int((hold - now).total_seconds()) + 1,
            "A login code was asked for a moment ago, or Telegram asked to wait. "
            f"Try again in {int((hold - now).total_seconds()) + 1} seconds.",
        )
    with _guard:
        _not_before[user.id] = now + timedelta(seconds=START_GAP_SECONDS)
    _drop(user.id)
    try:
        sent = _client().request_code(ApiKeys(int(api_id), api_hash), phone)
    except ClientError as exc:
        raise _refused(user, exc, now) from None
    sealed = _seal(
        {
            "api_id": api_id,
            "api_hash": api_hash,
            "phone": phone,
            "session": sent.session,
            "code_hash": sent.code_hash,
        }
    )
    with _guard:
        _pending[user.id] = _Pending(now + timedelta(seconds=PENDING_SECONDS), CODE, 0, sealed)
    return status(user)


def _wrong(user: User, pending: _Pending, what: str) -> ValidationError:
    pending.tries += 1
    left = MAX_TRIES - pending.tries
    if left <= 0:
        _drop(user.id)
        return ValidationError(f"Telegram did not accept the {what}. Start the login again.")
    return ValidationError(
        f"Telegram did not accept the {what}. {left} more tries.", {"tries_left": left}
    )


def submit_code(db: Session, user: User, code: str) -> dict[str, Any]:
    """Step 2: the code the user read in their Telegram app."""
    _require_on()
    now = now_utc()
    pending, values = _open(user, CODE, now)
    code = re.sub(r"[\s-]", "", code)
    if CODE_PATTERN.match(code) is None:
        raise ValidationError("The login code is 4 to 8 digits.")
    keys = ApiKeys(int(values["api_id"]), values["api_hash"])
    try:
        result = _client().submit_code(
            keys, values["session"], values["phone"], code, values["code_hash"]
        )
    except ClientError as exc:
        if exc.kind == "code_invalid":
            raise _wrong(user, pending, "code") from None
        if exc.kind == "code_expired":
            _drop(user.id)
            raise ValidationError(
                "Telegram says the code has expired. Start the login again."
            ) from None
        raise _refused(user, exc, now) from None
    if isinstance(result, PasswordNeeded):
        values["session"] = result.session
        with _guard:
            _pending[user.id] = _Pending(
                now + timedelta(seconds=PENDING_SECONDS), PASSWORD, 0, _seal(values)
            )
        return status(user)
    return _finish(db, user, keys, result)


def submit_password(db: Session, user: User, password: str) -> dict[str, Any]:
    """Step 3, only for an account with two-step verification. `password` is used for this one
    call: it is not written anywhere, not put in an error and not returned."""
    _require_on()
    now = now_utc()
    pending, values = _open(user, PASSWORD, now)
    if not password or len(password) > MAX_PASSWORD:
        raise ValidationError("Type the two-step verification password of the Telegram account.")
    keys = ApiKeys(int(values["api_id"]), values["api_hash"])
    try:
        result = _client().submit_password(keys, values["session"], password)
    except ClientError as exc:
        if exc.kind == "password_invalid":
            raise _wrong(user, pending, "password") from None
        raise _refused(user, exc, now) from None
    return _finish(db, user, keys, result)


def _finish(db: Session, user: User, keys: ApiKeys, result: SignedIn) -> dict[str, Any]:
    """Store the session, encrypted, as the user's connection. The phone number is not kept."""
    _drop(user.id)
    secrets = {
        "api_id": str(keys.api_id),
        "api_hash": keys.api_hash,
        "session": result.session,
        "user_id": str(result.user_id),
    }
    previous = service.get_connection(db, user)
    if previous is not None and previous.reader_id == READER_ID:
        try:  # the same account logged in again keeps its linked chats
            kept = service.credentials_of(previous).get(service.PEERS)
        except crypto.CredentialsUnreadable:
            kept = ""
        if kept:
            secrets[service.PEERS] = kept
    try:
        connection = service.store_connection(
            db,
            user,
            reader_id=READER_ID,
            account_key=f"user:{result.user_id}",
            secrets=secrets,
            account_name=result.name,
        )
    except ValidationError:
        _client().end_session(keys, result.session)  # not stored, so not left logged in
        raise
    return {**status(user), "step": "done", "connection": service.connection_public(connection)}


def cancel(user: User) -> None:
    """Throw the half-finished login away. It was never a usable session."""
    _drop(user.id)
