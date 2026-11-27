"""A reader that answers from a script, for tests and walks. It talks to no network."""

from __future__ import annotations

import hashlib

from app.brokers.contract import FieldSpec
from app.telegram.contract import (
    Credentials,
    IncomingMessage,
    ReaderDescriptor,
    ReaderError,
    ReaderIdentity,
    ReadResult,
)

FAKE = ReaderDescriptor(
    id="fake",
    name="Fake reader",
    fields=(FieldSpec("token", "Token", secret=True),),
    reads="Whatever the test queued.",
)


class FakeReader:
    """`queue` holds what the next read returns: a list of messages, or an error to raise."""

    descriptor = FAKE

    def __init__(self) -> None:
        self.queue: list[list[IncomingMessage] | ReaderError] = []
        self.cursors: list[str] = []  # the cursor each read was given
        self.tokens: list[str] = []

    def push(self, *messages: IncomingMessage) -> None:
        self.queue.append(list(messages))

    def fail(self, error: ReaderError) -> None:
        self.queue.append(error)

    def validate(self, credentials: Credentials) -> list[str]:
        return [] if credentials.get("token") else ["Token is required"]

    def account_key(self, credentials: Credentials) -> str:
        return "fake-" + hashlib.sha256(credentials.get("token").encode()).hexdigest()[:8]

    def identify(self, credentials: Credentials) -> ReaderIdentity:
        return ReaderIdentity(self.account_key(credentials), "fake_bot")

    def read(self, credentials: Credentials, cursor: str) -> ReadResult:
        self.cursors.append(cursor)
        self.tokens.append(credentials.get("token"))
        position = int(cursor or "0")
        if not self.queue:
            return ReadResult((), str(position))
        step = self.queue.pop(0)
        if isinstance(step, ReaderError):
            raise step
        return ReadResult(tuple(step), str(position + len(step)))
