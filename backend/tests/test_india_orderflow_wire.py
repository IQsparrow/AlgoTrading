"""The Upstox message reader, against bytes written by Google's protobuf library (7.37.1) from the
field list of the official MarketDataFeed.proto. The fixture file holds those bytes as hex."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.india_orderflow.providers.upstox_wire import Ltpc, Quote, decode
from app.orderflow.types import InvalidData

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "india_orderflow" / "upstox_wire.json").read_text()
)


def message(name: str) -> bytes:
    return bytes.fromhex(FIXTURES[name])


def test_the_market_message_names_each_segment_and_its_state():
    response = decode(message("market_info"))
    assert response.type == "market_info"
    assert response.current_ts == 1732775008661
    assert response.market == {
        "NSE_FO": "NORMAL_OPEN",
        "NSE_EQ": "PRE_OPEN_START",  # the state numbered zero
        "MCX_FO": "NORMAL_CLOSE",
    }
    assert response.feeds == {}


def test_a_full_update_gives_price_five_levels_volume_and_open_interest():
    response = decode(message("live_full"))
    assert response.type == "live_feed"
    assert response.current_ts == 1740727891739
    feed = response.feeds["NSE_FO|45450"]
    assert feed.kind == "market"
    assert feed.mode == "full_d5"
    assert feed.ltpc == Ltpc(ltp=213.75, ltt=1740727891235, ltq=150, cp=494.05)
    assert feed.has_depth and len(feed.quotes) == 5
    assert feed.quotes[0] == Quote(bid_q=75, bid_p=213.45, ask_q=525, ask_p=213.9)
    assert feed.quotes[4] == Quote(bid_q=375, bid_p=213.25, ask_q=529, ask_p=214.1)
    assert (feed.atp, feed.vtt, feed.oi, feed.tbq, feed.tsq) == (
        272.9,
        779625,
        210000,
        46050,
        41850,
    )


def test_an_index_has_a_price_and_no_depth_and_a_price_only_feed_is_read():
    feeds = decode(message("live_full")).feeds
    index = feeds["NSE_INDEX|Nifty 50"]
    assert (index.kind, index.has_depth, index.quotes) == ("index", False, ())
    assert index.ltpc == Ltpc(ltp=24123.45, ltt=1740727891000, ltq=0, cp=24001.1)
    plain = feeds["NSE_EQ|INE002A01018"]
    assert (plain.kind, plain.mode) == ("ltpc", "ltpc")
    assert plain.ltpc == Ltpc(ltp=1290.5, ltt=1740727890000, ltq=12, cp=1288.0)


def test_thirty_levels_arrive_in_the_same_message_form():
    response = decode(message("initial_d30"))
    feed = response.feeds["NSE_FO|61755"]
    assert (response.type, feed.mode, len(feed.quotes)) == ("initial_feed", "full_d30", 30)
    assert feed.quotes[29] == Quote(bid_q=2250, bid_p=212.0, ask_q=554, ask_p=215.35)


def test_the_one_level_mode_is_read():
    feed = decode(message("first_level")).feeds["NSE_FO|45451"]
    assert (feed.kind, feed.mode, feed.vtt, feed.oi) == (
        "first_level",
        "option_greeks",
        5000,
        120000,
    )
    assert feed.quotes == (Quote(bid_q=150, bid_p=101.15, ask_q=225, ask_p=101.25),)


def test_an_empty_slot_and_a_missing_depth_part_are_told_apart():
    thin = decode(message("thin_book")).feeds["NSE_FO|70001"]
    assert thin.has_depth and len(thin.quotes) == 2
    assert thin.quotes[1] == Quote(bid_q=300, bid_p=10.0, ask_q=0, ask_p=0.0)  # no ask in row two
    assert (thin.ltpc, thin.vtt) == (Ltpc(cp=12.0), 0)  # nothing traded yet: zeros are not sent
    bare = decode(message("no_depth")).feeds["NSE_FO|45450"]
    assert (bare.has_depth, bare.quotes, bare.vtt) == (False, (), 779700)


def test_a_field_added_later_is_skipped():
    later = message("live_full") + b"\x98\x06\x01" + b"\xa2\x06\x03abc"  # fields 99 and 100
    assert decode(later) == decode(message("live_full"))


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_a_message_cut_anywhere_is_read_or_refused_never_misread_as_a_crash(name: str):
    whole = message(name)
    for cut in range(len(whole)):
        try:
            decode(whole[:cut])
        except InvalidData:
            pass


@pytest.mark.parametrize(
    "raw",
    [
        b"\x1a\x01\x00",  # the send time as bytes, not a number
        b"\x12\x05\x0a\x01k\x10\x01",  # a feed that is a number
        b"\x0b",  # a group, which this format does not use
        b"\x00\x01",  # field number zero
        b"\x18" + b"\xff" * 11,  # a number that never ends
        b"\x12\x7f\x0a",  # a length longer than the message
    ],
)
def test_a_malformed_message_is_refused(raw: bytes):
    with pytest.raises(InvalidData):
        decode(raw)


def test_a_negative_whole_number_is_read_as_negative():
    # currentTs = -458 as protobuf writes a negative int64: ten bytes.
    raw = b"\x18" + bytes.fromhex("b6fcffffffffffffff01")
    assert decode(raw).current_ts == -458
