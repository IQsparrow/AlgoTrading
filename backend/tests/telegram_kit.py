"""Conformance kit for Telegram readers (D107, docs/27 section 1).

`assert_conforms(reader, sample)` is the bar every reader must clear. `sample` maps every
required field to a made-up value. The reader under test must already have a transport or a
script that answers without the network.
"""

from __future__ import annotations

import json
import re

from app.telegram.contract import Credentials, IncomingMessage, ReadResult, TelegramReader

ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
LOGIN_WORDS = re.compile(r"login|sign_in|password|send_code|send_message|post", re.IGNORECASE)


def assert_conforms(reader: TelegramReader, sample: dict[str, str]) -> None:
    d = reader.descriptor
    assert ID_PATTERN.match(d.id), "id must be a short lowercase slug"
    assert d.name.strip() and d.reads.strip(), "name and what it reads are required"
    names = [f.name for f in d.fields]
    assert len(names) == len(set(names)), "field names must be unique"
    assert d.field_names(secret=True), "at least one secret field"

    # A reader only reads: no method that logs in for the user or writes to Telegram.
    public = [n for n in dir(reader) if not n.startswith("_") and callable(getattr(reader, n))]
    assert [n for n in public if LOGIN_WORDS.search(n) and n != "post"] == []

    # Validation needs no network and reports what is missing.
    assert reader.validate(Credentials()) != []
    credentials = Credentials(secrets=dict(sample))
    assert reader.validate(credentials) == []

    # Nothing secret leaks through the description, a repr or the account key.
    described = json.dumps(d.to_public())
    key = reader.account_key(credentials)
    assert key and len(key) <= 64
    for name in d.field_names(secret=True):
        assert sample[name] not in described
        assert sample[name] not in repr(credentials)
        assert sample[name] not in key

    # A read returns messages and a cursor that does not go backwards.
    first = reader.read(credentials, "")
    assert isinstance(first, ReadResult)
    assert all(isinstance(m, IncomingMessage) for m in first.messages)
    second = reader.read(credentials, first.cursor)
    assert int(second.cursor or "0") >= int(first.cursor or "0")
    for message in (*first.messages, *second.messages):
        assert isinstance(message.chat_id, int) and isinstance(message.message_id, int)
        assert message.sent_at is None or message.sent_at.tzinfo is not None
