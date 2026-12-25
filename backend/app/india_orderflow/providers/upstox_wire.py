"""Reads Upstox's Market Data Feed V3 messages (Protobuf wire format) without a library.

Field numbers are from the official `MarketDataFeed.proto`, read on 2026-12-25
(docs/indian-orderflow/02). Only what the order flow uses is kept: prices, depth, volume, open
interest and the market state. Greeks, candles and closing-auction fields are skipped, and so is
any field added later. The tests check this reader against bytes written by Google's own library.

In this format a number that is zero is simply not sent, so "0" here can also mean "not sent".
"""

from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import dataclass, field

from app.orderflow.types import InvalidData

VARINT, FIXED64, BYTES, FIXED32 = 0, 1, 2, 5
RESPONSE_TYPES = ("initial_feed", "live_feed", "market_info")
REQUEST_MODES = ("ltpc", "full_d5", "option_greeks", "full_d30")
MARKET_STATES = (
    "PRE_OPEN_START",
    "PRE_OPEN_END",
    "NORMAL_OPEN",
    "NORMAL_CLOSE",
    "CLOSING_START",
    "CLOSING_END",
)


@dataclass(frozen=True)
class Ltpc:
    ltp: float = 0.0  # last traded price
    ltt: int = 0  # its time, UTC milliseconds
    ltq: int = 0  # its quantity
    cp: float = 0.0  # previous close


@dataclass(frozen=True)
class Quote:
    """One row of depth: the bid and the ask of the same rank."""

    bid_q: int = 0
    bid_p: float = 0.0
    ask_q: int = 0
    ask_p: float = 0.0


@dataclass(frozen=True)
class Feed:
    kind: str = ""  # ltpc, market, index, first_level; "" when the message held none of them
    ltpc: Ltpc | None = None
    quotes: tuple[Quote, ...] = ()
    has_depth: bool = False  # the depth part was in the message, even if it held no rows
    atp: float = 0.0  # average traded price
    vtt: int = 0  # volume traded today
    oi: float = 0.0
    tbq: float = 0.0  # total buy quantity
    tsq: float = 0.0
    mode: str = REQUEST_MODES[0]  # the mode the server says it is sending


@dataclass(frozen=True)
class Response:
    type: str = RESPONSE_TYPES[0]
    feeds: dict[str, Feed] = field(default_factory=dict)
    current_ts: int = 0
    market: dict[str, str] = field(default_factory=dict)  # segment to its state


def _varint(data: bytes, pos: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        if pos >= len(data) or shift > 63:
            raise InvalidData("a number in the message is cut off or too long")
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, pos
        shift += 7


def fields(data: bytes) -> Iterator[tuple[int, int, int | bytes]]:
    """Each field of one message: its number, its wire type and its raw value."""
    pos, end = 0, len(data)
    while pos < end:
        key, pos = _varint(data, pos)
        number, wire = key >> 3, key & 7
        value: int | bytes
        if wire == VARINT:
            value, pos = _varint(data, pos)
        elif wire in (FIXED64, FIXED32):
            size = 8 if wire == FIXED64 else 4
            value, pos = data[pos : pos + size], pos + size
        elif wire == BYTES:
            size, pos = _varint(data, pos)
            value, pos = data[pos : pos + size], pos + size
        else:
            raise InvalidData(f"wire type {wire} is not part of this message format")
        if pos > end or number == 0:
            raise InvalidData("the message is cut off")
        yield number, wire, value


def _double(wire: int, value: int | bytes) -> float:
    if wire != FIXED64 or not isinstance(value, bytes):
        raise InvalidData("a price field does not hold a floating-point number")
    return float(struct.unpack("<d", value)[0])


def _int(wire: int, value: int | bytes) -> int:
    """A signed 64-bit whole number."""
    if wire != VARINT or not isinstance(value, int):
        raise InvalidData("a whole-number field holds something else")
    return value - (1 << 64) if value >= 1 << 63 else value


def _bytes(wire: int, value: int | bytes) -> bytes:
    if wire != BYTES or not isinstance(value, bytes):
        raise InvalidData("a nested field holds something else")
    return value


def _name(names: tuple[str, ...], wire: int, value: int | bytes) -> str:
    number = _int(wire, value)
    return names[number] if 0 <= number < len(names) else f"UNKNOWN_{number}"


def _ltpc(data: bytes) -> Ltpc:
    ltp = cp = 0.0
    ltt = ltq = 0
    for number, wire, value in fields(data):
        if number == 1:
            ltp = _double(wire, value)
        elif number == 2:
            ltt = _int(wire, value)
        elif number == 3:
            ltq = _int(wire, value)
        elif number == 4:
            cp = _double(wire, value)
    return Ltpc(ltp, ltt, ltq, cp)


def _quote(data: bytes) -> Quote:
    bid_q = ask_q = 0
    bid_p = ask_p = 0.0
    for number, wire, value in fields(data):
        if number == 1:
            bid_q = _int(wire, value)
        elif number == 2:
            bid_p = _double(wire, value)
        elif number == 3:
            ask_q = _int(wire, value)
        elif number == 4:
            ask_p = _double(wire, value)
    return Quote(bid_q, bid_p, ask_q, ask_p)


def _quotes(data: bytes) -> tuple[Quote, ...]:
    return tuple(_quote(_bytes(wire, value)) for number, wire, value in fields(data) if number == 1)


def _market_full(data: bytes, mode: str) -> Feed:
    ltpc: Ltpc | None = None
    quotes: tuple[Quote, ...] = ()
    has_depth = False
    atp = oi = tbq = tsq = 0.0
    vtt = 0
    for number, wire, value in fields(data):
        if number == 1:
            ltpc = _ltpc(_bytes(wire, value))
        elif number == 2:
            quotes, has_depth = _quotes(_bytes(wire, value)), True
        elif number == 5:
            atp = _double(wire, value)
        elif number == 6:
            vtt = _int(wire, value)
        elif number == 7:
            oi = _double(wire, value)
        elif number == 9:
            tbq = _double(wire, value)
        elif number == 10:
            tsq = _double(wire, value)
    return Feed("market", ltpc, quotes, has_depth, atp, vtt, oi, tbq, tsq, mode)


def _first_level(data: bytes, mode: str) -> Feed:
    """Last price, one row of depth, volume and open interest (the option-greeks mode)."""
    ltpc: Ltpc | None = None
    quotes: tuple[Quote, ...] = ()
    vtt, oi = 0, 0.0
    for number, wire, value in fields(data):
        if number == 1:
            ltpc = _ltpc(_bytes(wire, value))
        elif number == 2:
            quotes = (_quote(_bytes(wire, value)),)
        elif number == 4:
            vtt = _int(wire, value)
        elif number == 5:
            oi = _double(wire, value)
    return Feed("first_level", ltpc, quotes, bool(quotes), vtt=vtt, oi=oi, mode=mode)


def _full(data: bytes, mode: str) -> Feed:
    for number, wire, value in fields(data):
        if number == 1:
            return _market_full(_bytes(wire, value), mode)
        if number == 2:  # an index: last price and candles, no depth
            for inner, inner_wire, inner_value in fields(_bytes(wire, value)):
                if inner == 1:
                    return Feed("index", _ltpc(_bytes(inner_wire, inner_value)), mode=mode)
            return Feed("index", mode=mode)
    return Feed(mode=mode)


def _feed(data: bytes) -> Feed:
    parts = list(fields(data))
    mode = REQUEST_MODES[0]
    for number, wire, value in parts:
        if number == 4:
            mode = _name(REQUEST_MODES, wire, value)
    for number, wire, value in parts:
        if number == 1:
            return Feed("ltpc", _ltpc(_bytes(wire, value)), mode=mode)
        if number == 2:
            return _full(_bytes(wire, value), mode)
        if number == 3:
            return _first_level(_bytes(wire, value), mode)
    return Feed(mode=mode)


def _entry(data: bytes) -> tuple[str, int, int | bytes]:
    """One entry of a map: its text key, and the value still raw (wire type, value)."""
    key, wire = "", VARINT
    value: int | bytes = 0  # a value that is zero is not sent
    for number, field_wire, field_value in fields(data):
        if number == 1:
            key = _bytes(field_wire, field_value).decode("utf-8", "replace")
        elif number == 2:
            wire, value = field_wire, field_value
    return key, wire, value


def decode(data: bytes) -> Response:
    """One message from the feed. Raises `InvalidData` when it cannot be read."""
    kind = RESPONSE_TYPES[0]
    feeds: dict[str, Feed] = {}
    current_ts = 0
    market: dict[str, str] = {}
    for number, wire, value in fields(data):
        if number == 1:
            kind = _name(RESPONSE_TYPES, wire, value)
        elif number == 2:
            key, entry_wire, entry_value = _entry(_bytes(wire, value))
            feeds[key] = _feed(_bytes(entry_wire, entry_value)) if entry_value else Feed()
        elif number == 3:
            current_ts = _int(wire, value)
        elif number == 4:
            for inner, inner_wire, inner_value in fields(_bytes(wire, value)):
                if inner == 1:  # segmentStatus
                    segment, state_wire, state = _entry(_bytes(inner_wire, inner_value))
                    market[segment] = _name(MARKET_STATES, state_wire, state)
    return Response(kind, feeds, current_ts, market)
