"""Owner account script (D5): one owner, a reset only with the flag, and only the hash stored."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.core.security import verify_password
from app.db.models import User
from scripts.create_owner import OwnerError, run, set_owner

NEW_PASSWORD = "correct horse battery"
OTHER_PASSWORD = "a different long passphrase"


def _answers(*passwords: str):
    queue = list(passwords)
    return lambda prompt: queue.pop(0)


def _run(
    session_factory, argv: list[str], *passwords: str, email: str = "owner@example.com"
) -> int:
    return run(
        argv,
        ask=lambda prompt: email,
        ask_secret=_answers(*passwords),
        session_factory=session_factory,
    )


def test_creates_the_owner_and_stores_only_the_hash(session_factory, db, capsys):
    code = _run(session_factory, [], NEW_PASSWORD, NEW_PASSWORD)
    assert code == 0
    users = db.scalars(select(User)).all()
    assert [u.email for u in users] == ["owner@example.com"]
    assert users[0].password_hash != NEW_PASSWORD
    assert verify_password(NEW_PASSWORD, users[0].password_hash)
    output = capsys.readouterr()
    assert NEW_PASSWORD not in output.out + output.err


def test_refuses_a_second_owner_without_the_reset_flag(session_factory, db):
    _run(session_factory, [], NEW_PASSWORD, NEW_PASSWORD)
    before = db.scalar(select(User.password_hash))
    code = _run(session_factory, [], OTHER_PASSWORD, OTHER_PASSWORD, email="other@example.com")
    assert code == 1
    assert db.scalar(select(func.count()).select_from(User)) == 1
    assert db.scalar(select(User.password_hash)) == before


def test_reset_changes_only_the_password_of_that_user(session_factory, db):
    _run(session_factory, [], NEW_PASSWORD, NEW_PASSWORD)
    code = _run(
        session_factory,
        ["--reset-password"],
        OTHER_PASSWORD,
        OTHER_PASSWORD,
    )
    assert code == 0
    user = db.scalar(select(User))
    assert verify_password(OTHER_PASSWORD, user.password_hash)
    assert not verify_password(NEW_PASSWORD, user.password_hash)
    assert db.scalar(select(func.count()).select_from(User)) == 1


def test_reset_refuses_an_email_that_is_not_a_user(session_factory, db):
    _run(session_factory, [], NEW_PASSWORD, NEW_PASSWORD)
    code = _run(
        session_factory,
        ["--reset-password"],
        OTHER_PASSWORD,
        OTHER_PASSWORD,
        email="nobody@example.com",
    )
    assert code == 1
    assert verify_password(NEW_PASSWORD, db.scalar(select(User.password_hash)))


def test_a_short_password_writes_nothing(session_factory, db):
    code = _run(session_factory, [], "too short", "too short")
    assert code == 1
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_a_password_over_the_bcrypt_limit_writes_nothing(session_factory, db):
    long_password = "p" * 73
    code = _run(session_factory, [], long_password, long_password)
    assert code == 1
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_mismatched_confirmation_writes_nothing(session_factory, db, capsys):
    code = _run(session_factory, [], NEW_PASSWORD, OTHER_PASSWORD)
    assert code == 1
    assert db.scalar(select(func.count()).select_from(User)) == 0
    assert "do not match" in capsys.readouterr().err


@pytest.mark.parametrize("email", ["no-at-sign", "has space@example.com", ""])
def test_a_bad_email_writes_nothing(session_factory, db, email):
    code = _run(session_factory, [], NEW_PASSWORD, NEW_PASSWORD, email=email)
    assert code == 1
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_set_owner_rejects_a_short_password(db):
    with pytest.raises(OwnerError, match="at least 12"):
        set_owner(db, "owner@example.com", "short", reset=False)
