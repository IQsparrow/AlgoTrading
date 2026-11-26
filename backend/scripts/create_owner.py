"""Create the owner account on a new install, such as the VPS (D5).

Prompts for the email and the password (no echo, typed twice) and stores only the bcrypt hash.
Refuses when a user already exists, unless --reset-password is given; that changes the password
of the user with the given email and nothing else.

Run: python -m scripts.create_owner [--email EMAIL] [--reset-password]
"""

from __future__ import annotations

import argparse
import getpass
import sys
from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.base import SessionLocal
from app.db.models import User

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_BYTES = 72  # bcrypt uses at most 72 bytes


class OwnerError(Exception):
    """The owner account was not created or changed."""


def set_owner(db: Session, email: str, password: str, *, reset: bool) -> str:
    """Create the owner, or reset the password of the user with this email. Returns the action."""
    email = email.strip()
    if "@" not in email or " " in email:
        raise OwnerError("the email must look like name@example.com")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise OwnerError(f"the password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise OwnerError(f"the password must be at most {MAX_PASSWORD_BYTES} bytes")
    if db.scalar(select(func.count()).select_from(User)):
        if not reset:
            raise OwnerError(
                "an owner already exists; re-run with --reset-password to change its password"
            )
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            raise OwnerError(
                f"no user has the email {email}; --reset-password changes an existing user only"
            )
        user.password_hash = hash_password(password)
        db.commit()
        return "reset"
    db.add(User(email=email, password_hash=hash_password(password)))
    db.commit()
    return "created"


def run(
    argv: list[str] | None = None,
    *,
    ask: Callable[[str], str] = input,
    ask_secret: Callable[[str], str] = getpass.getpass,
    session_factory: Callable[[], Session] = SessionLocal,
) -> int:
    parser = argparse.ArgumentParser(description="Create or reset the owner account.")
    parser.add_argument("--email", default=None)
    parser.add_argument("--reset-password", action="store_true")
    args = parser.parse_args(argv)
    email = args.email or ask("Owner email: ")
    password = ask_secret("Password: ")
    if password != ask_secret("Repeat password: "):
        print("error: the passwords do not match; nothing was changed", file=sys.stderr)
        return 1
    with session_factory() as db:
        try:
            action = set_owner(db, email, password, reset=args.reset_password)
        except OwnerError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    print(f"owner {action}: {email.strip()}")
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
