"""Rule documents checked against the order flow (OF-1003): each figure, no look-ahead, missing
data, live equal to replay, the routes and the alert."""

from __future__ import annotations

import asyncio
import random
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.alerts.service import AlertService, set_alerts
from app.core.errors import ValidationError
from app.core.security import create_access_token
from app.db import base as database
from app.db.models import User
from app.orderflow import history, preference, rules
from app.orderflow import service as orderflow_service
from app.orderflow.adapters.mock import MOCK_INSTRUMENT
from app.orderflow.flow import DAY, HOUR, MINUTE, SECOND, Bar
from app.orderflow.heatmap import Column, take
from app.orderflow.marks import Mark, Marks, Standing
from app.orderflow.profile import Minutes, Part
from app.orderflow.replay import ReplayEngine
from app.orderflow.rules import Facts, begins, evaluate, refuse, span
from app.orderflow.strategy_alert import StrategyAlert, Watched, watched
from app.orderflow.structure import breaks, divergences, gaps, swings
from app.orderflow.types import TradePrint
from app.orderflow.walls import Kind
from app.strategies.dsl import StrategyDSL
from app.strategies.orderflow import METRICS
from tests.test_orderflow_heatmap import book
from tests.test_orderflow_recorder import BEGIN, Venue, _collector, _run
from tests.test_orderflow_replay import _at, found, record
from tests.test_orderflow_walls_api import event
from tests.test_strategy_orderflow import doc, flow, saved

GOLD = MOCK_INSTRUMENT.instrument_id  # tick 0.01, lot step 0.001
T0 = BEGIN // DAY * DAY  # 00:00 UTC
P = 400_000


def minutes_of(bars: list, *, begin=T0, lost=()) -> Minutes:
    """Each bar a list of (side, quantity in steps, price above 4000.00 in ticks). A minute before
    them, so that the first is known to be whole. `lost`: minutes in which a trade is missing."""
    parts, number = [], 0
    for n, trades in enumerate([[("BUY", 1, 0)], *bars]):
        bar, levels = Bar(begin + (n - 1) * MINUTE), {}
        for k, (side, qty, above) in enumerate(trades):
            number += 1 + (k == 1 and n - 1 in lost)
            at = bar.start_ms
            bar.add(TradePrint(number, P + above, qty, None, side, at, at, "test"))
            levels.setdefault(P + above, [0, 0])[side == "SELL"] += qty
        if trades:
            parts.append(Part(bar, levels))
    return Minutes(parts, open_end=True)


def facts(bars: list, *, marks=(), events=(), begin=T0, lost=()) -> Facts:
    minutes = minutes_of(bars, begin=begin, lost=lost)
    return Facts(MOCK_INSTRUMENT, minutes, {m.at_ms: m for m in marks}, list(events))


def rule(*conditions, timeframe="1m", **more) -> StrategyDSL:
    return StrategyDSL.model_validate(doc(*conditions, timeframe=timeframe, **more))


def read(source: Facts, count: int, cond: dict, *, length=MINUTE, timeframe="1m") -> list:
    """The value of one condition at each bar, or why there is none."""
    first = max(p.bar.start_ms for p in source.minutes.parts[:1]) + MINUTE
    first -= first % length
    seen = evaluate(rule(cond, timeframe=timeframe), source, first, first + count * length)
    out = []
    for n in range(count):
        checks = {c.path: c for c in seen.checks(first + n * length)}
        check = checks["entry.conditions[0]"]
        out.append(check.why if check.value is None else str(check.value))
    return out


FIVE = [
    [("BUY", 3000, 0), ("SELL", 1000, 5)],
    [("BUY", 2000, 10)],
    [("SELL", 5000, 3)],
    [],
    [("SELL", 1000, -10)],
]


@pytest.mark.parametrize(
    ("cond", "answers"),
    [
        (flow("delta"), ["2.000", "2.000", "-5.000", "0.000", "-1.000"]),
        (flow("delta_percent"), ["50.0", "100.0", "-100.0", rules.QUIET, "-100.0"]),
        (
            flow("delta_streak"),
            ["trades are missing in the bars before"] * 2 + ["-1", "0", "-1"],
        ),
        (flow("cvd_session"), ["2.000", "4.000", "-1.000", "-1.000", "-2.000"]),
        (
            flow("cvd_change", bars=3),
            ["trades are missing in the last 3 bars"] * 2 + ["-1.000", "-3.000", "-6.000"],
        ),
        # The day: 3000 @ 0, 1000 @ 5, 2000 @ 10, 5000 @ 3. VWAP 1.25, 4.1666, 3.6363 ticks.
        (flow("vwap_distance")["metric"], ["0.0375", "0.0583", "-0.0064"]),
        # Rows of ten prices: 0 to 9 holds the most. Inside it the distance is 0.
        (flow("poc_distance")["metric"], ["0.00", "0.01", "0.00", rules.QUIET, "-0.10"]),
        # 70% needs both rows after bar 1 (0 to 19), then only the first one again.
        (flow("vah_distance")["metric"], ["-0.04", "-0.09", "-0.06", rules.QUIET, "-0.19"]),
        (flow("val_distance")["metric"], ["0.05", "0.10", "0.03", rules.QUIET, "-0.10"]),
    ],
)
def test_figures_worked_by_hand(cond, answers):
    cond = flow(cond) if isinstance(cond, str) else cond
    assert read(facts(FIVE), len(answers), cond) == answers


def test_the_volume_rank_counts_the_bars_before():
    bars = [[("BUY", 100 + n, 0)] for n in range(20)] + [[("BUY", 105, 0)], [("BUY", 500, 0)]]
    answers = read(facts(bars), 22, flow("volume_percentile", bars=20))
    # The minute before the first bar has nothing before it, so bar 19 lacks a proven bar.
    assert answers[19] == "trades are missing in the last 21 bars"
    assert answers[20:] == ["25.0", "100.0"]


def test_imbalances_as_in_the_footprint():
    # Buying at 1, 2 and 3 meets selling one price below. Row 0 has nothing below it.
    bar = [("BUY", 900, 0)]
    for above in (1, 2, 3):
        bar += [("BUY", 3000, above), ("SELL", 1000, above - 1)]
    source = facts([bar])
    tick = {"row": 1, "ratio": 3}
    assert read(source, 1, flow("imbalance_count", side="BUY", **tick)) == ["3"]
    assert read(source, 1, flow("stacked_imbalance", side="BUY", **tick)) == ["1"]
    assert read(source, 1, flow("stacked_imbalance", side="SELL", **tick)) == ["0"]
    assert read(source, 1, flow("imbalance_count", side="BUY", row=1, ratio=4)) == ["0"]
    assert read(source, 1, flow("imbalance_count", side="BUY", min_qty="3", **tick)) == ["3"]
    assert read(source, 1, flow("imbalance_count", side="BUY", min_qty="3.0005", **tick)) == ["0"]


def mark(n: int, *walls, seconds=60, begin=T0) -> Mark:
    """The end of bar n: bid 4000.00, ask 4000.02."""
    share = {5: Decimal("0.5"), 10: Decimal("-0.25"), 20: None}
    return Mark(begin + (n + 1) * MINUTE, seconds, P, P + 2, share, walls)


def test_the_book_at_the_end_of_the_bar():
    near = Standing("BID", P - 20, 50_000, 45, 90)
    far = Standing("BID", P - 100, 90_000, 80, 600)
    source = facts([[("BUY", 1, 0)]] * 3, marks=[mark(0, far, near), mark(1)])
    assert read(source, 3, flow("dom_imbalance", levels=5)) == ["0.5", "0.5", rules.NO_BOOK]
    assert "not proven that far" in read(source, 1, flow("dom_imbalance", levels=20))[0]
    assert read(source, 3, flow("spread")) == ["0.02", "0.02", rules.NO_BOOK]
    none = "no such wall stood at the end of this bar"
    assert read(source, 3, flow("wall_distance")) == ["0.21", none, rules.NO_BOOK]
    assert read(source, 1, flow("wall_distance", min_score=60)) == ["1.01"]
    assert read(source, 1, flow("wall_size")) == ["50.000"]
    assert read(source, 1, flow("wall_age", min_score=80)) == ["600"]
    assert read(source, 1, flow("wall_age", side="ASK")) == [none]


def test_wall_events_belong_to_the_bar_they_happened_in():
    def at(second: int, kind=Kind.WITHDRAWN, **more):
        return event(kind, at_ms=T0 + second * SECOND, **more)

    bars, whole = [[("BUY", 1, 0)]] * 4, [mark(0), mark(1), mark(2, seconds=59)]
    events = [at(60), at(200, side="BID"), at(61, Kind.REPLENISHED, score=30)]
    source = facts(bars, marks=whole, events=events)
    unseen = "the order book was not seen for all of this bar"
    assert read(source, 4, flow("wall_withdrawn", side="ASK")) == ["1", "0", unseen, unseen]
    assert read(source, 4, flow("wall_withdrawn", side="BID"))[2:] == [unseen, "1"]
    assert read(source, 2, flow("wall_replenished", side="ASK")) == ["0", "1"]
    assert read(source, 2, flow("wall_replenished", side="ASK", min_score=40)) == ["0", "0"]
    assert read(source, 2, flow("data_whole", minutes=1)) == ["1", "1"]
    assert read(source, 3, flow("data_whole", minutes=1))[2] == "0"
    assert read(source, 2, flow("data_whole", minutes=5)) == ["0", "0"]


def test_a_gap_is_new_touched_and_filled_in_one_bar_each():
    def bar(high: int, low: int) -> list:
        return [("BUY", 10, high), ("BUY", 10, low)]

    bars = [bar(100, 95), bar(104, 99), bar(108, 102), bar(107, 101), bar(107, 101), bar(104, 100)]
    source = facts(bars)
    answers = {
        "NEW": ["0", "0", "1", "0", "0", "0"],
        "TOUCHED": ["0", "0", "0", "1", "0", "0"],
        "FILLED": ["0", "0", "0", "0", "0", "1"],
    }
    for what, expected in answers.items():
        assert read(source, 6, flow("price_gap", event=what, min_gap=1)) == expected
    assert read(source, 6, flow("price_gap", event="NEW", min_gap=5)) == ["0"] * 6
    assert read(source, 6, flow("price_gap", event="NEW", way="DOWN", min_gap=1)) == ["0"] * 6


def busy(count: int, seed: int, *, lost=(), begin=T0) -> Facts:
    rng, price, bars, marks, events = random.Random(seed), 0, [], [], []
    for n in range(count):
        bar = []
        for _ in range(rng.choice((0, 5, 20, 40))):
            price += rng.randint(-9, 9)
            bar.append((rng.choice(("BUY", "SELL")), rng.randint(1, 5000), price))
        bars.append(bar)
        side = rng.choice(("BID", "ASK"))
        walls = [Standing(side, P + price + rng.randint(-50, 50), 9_000, rng.randint(0, 99), 60)]
        if rng.random() < 0.9:
            marks.append(mark(n, *walls, begin=begin))
        kind = rng.choice((Kind.WITHDRAWN, Kind.REPLENISHED, Kind.CREATED))
        at = begin + n * MINUTE + rng.randint(1, 60) * SECOND
        events.append(event(kind, at_ms=at, side=side))
    return facts(bars, marks=marks, events=events, begin=begin, lost=lost)


ALL = [flow(metric) for metric in METRICS]
ALL += [
    flow("structure_break", kind="BOS", way="DOWN", swing=2),
    flow("structure_break", kind="CHOCH", way="UP", swing=2),
    flow("cvd_divergence", way="DOWN", swing=2),
    flow("price_gap", event="FILLED", way="DOWN", min_gap=1),
    {"type": "crossover", "left": "close", "right": "ema.value", "direction": "above"},
    {"type": "compare", "left": "close", "op": ">", "right": "vw"},
]
INDICATORS = [
    {"id": "ema", "type": "EMA", "params": {"period": 5}},
    {"id": "vw", "type": "VWAP", "params": {}},
]


def everything(op="OR", timeframe="1m") -> StrategyDSL:
    """All conditions, in groups of at most ten."""
    groups = [
        {"type": "group", "op": op, "conditions": ALL[k : k + 8]} for k in range(0, len(ALL), 8)
    ]
    return rule(*groups, timeframe=timeframe, indicators=INDICATORS)


@pytest.mark.parametrize("timeframe", ["1m", "5m"])
def test_what_comes_later_changes_no_bar(timeframe):
    """Cut the data after any bar: every bar up to there answers the same."""
    begin = T0 + 23 * HOUR  # over midnight, where the day's figures begin anew
    source, dsl = busy(200, 3, lost={70}, begin=begin), everything(timeframe=timeframe)
    length = 5 * MINUTE if timeframe == "5m" else MINUTE
    end = begin + 200 * MINUTE
    whole = evaluate(dsl, source, begin, end)
    assert len(whole.results) == 200 * MINUTE // length
    met: set[str] = set()
    for cut in range(begin + 10 * length, end, 7 * length):
        minutes = Minutes([p for p in source.minutes.parts if p.bar.start_ms < cut], True)
        marks = {at: m for at, m in source.marks.items() if at <= cut}
        events = [e for e in source.events if e.at_ms <= cut]
        part = evaluate(dsl, Facts(source.spec, minutes, marks, events), begin, cut)
        assert part.results == whole.results[: len(part.results)]
        checks = part.checks(cut - length)
        assert checks == whole.checks(cut - length)
        assert part.results[-1].end_ms == cut
        met |= {c.path for c in checks if c.met}
    assert len(met) > 15  # the test is no use if nothing is ever met


def test_a_bar_says_the_same_wherever_the_reading_begins():
    source, dsl = busy(120, 5), everything()
    end = T0 + 120 * MINUTE
    long, short = (evaluate(dsl, source, end - n * MINUTE, end) for n in (90, 1))
    assert long.results[-1:] == short.results
    assert long.checks(end - MINUTE) == short.checks(end - MINUTE)


def test_structure_agrees_with_the_structure_screen():
    source, count = busy(400, 11), 400
    end = T0 + count * MINUTE
    candles = rules.candles(source.minutes, T0, end, MINUTE, 1)[0]
    known = swings(candles, 2)
    marks = {
        ("structure_break", (("kind", b.kind), ("swing", 2), ("way", b.way))): set()
        for b in breaks(candles, known)
    }
    for b in breaks(candles, known):
        marks[("structure_break", (("kind", b.kind), ("swing", 2), ("way", b.way)))].add(b.known_ms)
    for d in divergences(candles, known):
        key = ("cvd_divergence", (("swing", 2), ("way", d.way)))
        marks.setdefault(key, set()).add(d.known_ms)
    for g in gaps(candles, 5):
        key = ("price_gap", (("event", "NEW"), ("min_gap", 5), ("way", g.way)))
        marks.setdefault(key, set()).add(g.known_ms)
    assert len(marks) >= 6
    for (metric, params), times in marks.items():
        answers = read(source, count, flow(metric, **dict(params)))
        assert {T0 + (n + 1) * MINUTE for n, a in enumerate(answers) if a == "1"} == times


def test_missing_trades_are_told_and_nothing_is_met():
    bars = [[("BUY", 1000, n), ("SELL", 10, n)] for n in range(30)]
    price = {"type": "compare", "left": "close", "op": ">", "right": {"const": "1"}}
    mean = {"type": "compare", "left": "close", "op": ">", "right": "sma"}
    sma = [{"id": "sma", "type": "SMA", "params": {"period": 3}}]
    source = facts(bars, lost={10})
    dsl = rule(flow("delta", ">", "0"), price, mean, flow("cvd_session"), indicators=sma)
    seen = evaluate(dsl, source, T0, T0 + 30 * MINUTE)
    assert [n for n, r in enumerate(seen.results) if not r.complete] == [10]

    def why(n: int) -> list[str]:
        return [c.why for c in seen.checks(T0 + n * MINUTE) if c.path.startswith("entry.")]

    assert why(9) == ["", "", "", ""] and seen.results[9].long_entry
    assert why(10) == [rules.NO_TRADES] * 3 + [rules.NO_DAY] and not seen.results[10].long_entry
    assert why(12) == ["", "", "the indicator needs 3 bars with every trade", rules.NO_DAY]
    assert why(13) == ["", "", "", rules.NO_DAY]
    met = [c.met for c in seen.checks(T0 + 13 * MINUTE)]
    assert met == [False, True, True, True, False, False, False]  # groups come first


def test_groups_and_sessions():
    up, down = flow("delta", ">", "0"), flow("delta", "<", "0")
    quiet = flow("volume_percentile", ">", "50")
    either = {"type": "group", "op": "OR", "conditions": [quiet, up]}
    source = facts(FIVE)
    both = evaluate(rule(either, flow("spread", ">=", "0")), source, T0, T0 + 5 * MINUTE)
    assert not any(r.long_entry for r in both.results)  # AND with a figure that is not there
    raw = doc(either, timeframe="1m", short_entry=doc(down)["entry"], short_exit=doc(up)["entry"])
    raw["context"]["market_sessions"] = ["tokyo"]
    seen = evaluate(StrategyDSL.model_validate(raw), source, T0, T0 + 5 * MINUTE).results
    assert [r.long_entry for r in seen] == [True, True, False, False, False]
    assert [r.short_entry for r in seen] == [False, False, True, False, True]
    assert [r.end_ms for r in begins(seen, "short")] == [seen[2].end_ms, seen[4].end_ms]
    assert begins(seen, "long") == []  # it held already at the first bar
    raw["context"]["market_sessions"] = ["new_york"]
    closed = evaluate(StrategyDSL.model_validate(raw), source, T0, T0 + 5 * MINUTE).results
    assert not any(r.long_entry or r.short_entry or r.in_session for r in closed)
    assert closed[2].long_exit  # an exit is never held back by a session


def test_what_cannot_be_checked_is_refused():
    option = doc(
        flow("delta"), option={"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"}
    )
    for raw in (doc(flow("delta"), timeframe="1d"), option):
        with pytest.raises(ValidationError):
            refuse(StrategyDSL.model_validate(raw))


def test_only_the_trades_that_are_needed_are_read():
    at = T0 + 13 * HOUR
    assert span(rule(flow("delta")), at, at + HOUR) == T0
    assert span(rule(flow("delta"), timeframe="60m"), T0 + HOUR, at) == T0 - HOUR
    assert span(rule(flow("cvd_change", bars=60)), T0, at) == T0 - 61 * MINUTE
    vwap = rule(flow("delta"), indicators=INDICATORS)
    assert span(vwap, T0, at) == T0 - 5 * HOUR - 30 * MINUTE  # 00:00 in India


def test_a_mark_is_made_only_at_the_end_of_a_proven_minute():
    marks = Marks()
    built = book({P - n: 100 for n in range(12)}, {P + 2 + n: 300 for n in range(12)})
    sample = take(built)
    assert sample is not None
    for second in [*range(60), *range(60, 119), *range(130, 180)]:
        marks.take(Column(T0 + second * SECOND, sample), [])
    assert [(m.at_ms - T0, m.seconds) for m in marks.kept] == [(60_000, 60), (180_000, 50)]
    assert marks.kept[0].imbalance == {5: Decimal("-0.50"), 10: Decimal("-0.50"), 20: None}
    assert (marks.kept[0].bid, marks.kept[0].ask) == (P, P + 2)


async def test_live_and_replay_agree(session_factory, db, tmp_path):
    venue = Venue(lose={2000})
    dsl, kept = everything(), {}

    def until(collector) -> bool:
        kept["live"] = collector
        return venue.now > BEGIN + 9 * MINUTE

    live = await record(session_factory, tmp_path, venue, until)
    engine = ReplayEngine(MOCK_INSTRUMENT, found(db, tmp_path), BEGIN)
    assert engine.advance(live["at"])
    seen = []
    for source in (kept["live"], engine):
        source.flow._down = False
        assert source.read_ms == BEGIN + 8 * MINUTE or source.read_ms == BEGIN + 9 * MINUTE
        end = BEGIN + 8 * MINUTE
        minutes = await history.minutes_of(source, BEGIN - DAY, end, None, MOCK_INSTRUMENT)
        known = Facts(MOCK_INSTRUMENT, minutes, *rules.book_facts(source))
        result = evaluate(dsl, known, BEGIN, end)
        seen.append((result.results, [result.checks(r.start_ms) for r in result.results]))
    assert seen[0] == seen[1] and len(seen[0][0]) == 8
    values = [c for checks in seen[0][1] for c in checks if c.value is not None]
    assert len({c.path for c in values}) > 15 and engine.marks.kept


async def test_the_routes(client, db, auth_headers, monkeypatch):
    venue = Venue()
    collector = _collector(venue)
    service = orderflow_service.OrderFlowService()
    service.collector = collector
    monkeypatch.setattr(orderflow_service, "_service", service)
    base = "/api/v1/orderflow"
    member = User(email="m@example.com", password_hash="x", role="member")
    db.add(member)
    db.commit()
    other = {"Authorization": f"Bearer {create_access_token(member.id)}"}

    assert client.get(f"{base}/strategy-conditions").status_code == 401
    listed = client.get(f"{base}/strategy-conditions", headers=other).json()
    assert [m["id"] for m in listed] == list(METRICS)

    entry = [flow("delta", ">", "0"), flow("spread", ">=", "0")]
    mine = saved(client, auth_headers, doc(*entry, timeframe="1m"))
    url = f"{base}/instruments/{GOLD}/strategy?version_id={mine.version}"
    assert client.get(url, headers=auth_headers).status_code == 404  # no contract yet
    await _run(collector, lambda: venue.now > BEGIN + 6 * MINUTE)
    collector.flow._down = False  # the test run ended; the feed did not

    answer = client.get(f"{url}&bars=4", headers=auth_headers)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["mode"] == "LIVE" and body["strategy"]["timeframe"] == "1m"
    assert len(body["bars"]) == 4 and body["shown"] == body["bars"][-1]["time"]
    assert body["bars"][-1]["short_entry"] is None
    checks = {c["path"]: c for c in body["checks"]}
    assert set(checks) == {"entry", "entry.conditions[0]", "entry.conditions[1]", "exit"} | {
        "exit.conditions[0]"
    }
    assert checks["entry"]["met"] == body["bars"][-1]["long_entry"]
    delta = client.get(f"{base}/instruments/{GOLD}/delta?interval=1m", headers=auth_headers).json()
    same = {b["time"]: b["delta"] for b in delta["bars"]}
    assert Decimal(checks["entry.conditions[0]"]["value"]) == Decimal(same[body["shown"]])
    second = body["bars"][1]["time"].replace("+", "%2B")
    earlier = client.get(f"{url}&bars=4&at={second}", headers=auth_headers).json()
    assert earlier["shown"] == body["bars"][1]["time"] and earlier["bars"] == body["bars"]
    assert client.get(url, headers=other).status_code == 404  # someone else's strategy
    for wrong in ("&bars=0", "&bars=201", "&at=2026-12-25T00:00:00"):
        assert client.get(url + wrong, headers=auth_headers).status_code == 422
    daily = {"timeframe": "1d", "conditions": []}
    price = {"type": "compare", "left": "close", "op": ">", "right": "open"}
    raw = doc(price, timeframe=daily["timeframe"]) | {"dsl_schema_version": "1.0"}
    raw["exit"] = doc(price)["entry"]
    day = saved(client, auth_headers, raw)
    refused = client.get(
        f"{base}/instruments/{GOLD}/strategy?version_id={day.version}", headers=auth_headers
    )
    assert refused.status_code == 422


async def test_the_replay_route(session_factory, db, tmp_path, client, auth_headers, monkeypatch):
    from app.core.config import get_settings

    venue = Venue()
    await record(session_factory, tmp_path / "raw", venue, lambda c: venue.now > BEGIN + 4 * MINUTE)
    monkeypatch.setattr(get_settings(), "orderflow_data_dir", str(tmp_path))
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    mine = saved(client, auth_headers, doc(flow("delta"), timeframe="1m"))
    base = "/api/v1/orderflow/replays"
    (day,) = client.get(f"{base}/days", headers=auth_headers).json()["days"]
    body = {k: day[k] for k in ("instrument_id", "from", "to")} | {"at": _at(150_000)}
    with client:
        opened = client.post(base, headers=auth_headers, json=body).json()
        url = f"{base}/{opened['id']}/strategy?version_id={mine.version}"
        seen = client.get(url, headers=auth_headers).json()
        assert seen["mode"] == "REPLAY"
        assert seen["bars"][-1]["known"][:23] == _at(120_000)[:23]  # nothing after the clock
        client.delete(f"{base}/{opened['id']}", headers=auth_headers)


def test_only_the_owner_picks_the_alert(client, db, auth_headers, monkeypatch):
    member = User(email="m@example.com", password_hash="x", role="member")
    db.add(member)
    db.commit()
    other = {"Authorization": f"Bearer {create_access_token(member.id)}"}
    service = orderflow_service.OrderFlowService()
    monkeypatch.setattr(orderflow_service, "_service", service)
    mine = saved(client, auth_headers, doc(flow("delta")))
    url, body = "/api/v1/orderflow/strategy-alert", {"version_id": mine.version}
    assert client.put(url, json=body).status_code == 401
    assert client.put(url, json=body, headers=other).status_code == 403
    set_view = client.put(url, json=body, headers=auth_headers).json()
    assert (set_view["version_id"], set_view["version"], set_view["name"]) == (
        mine.version,
        1,
        "Flow",
    )
    assert preference.load_strategy(db) == mine.version
    assert watched(db, mine.version) == service.strategy.watched
    assert client.get(url, headers=other).json()["version_id"] == mine.version
    unknown = client.put(url, json={"version_id": "none"}, headers=auth_headers)
    assert unknown.status_code == 404 and service.strategy.watched is not None
    off = client.put(url, json={"version_id": None}, headers=auth_headers).json()
    assert off["version_id"] is None and preference.load_strategy(db) is None
    with pytest.raises(LookupError):
        watched(db, "none")


def test_an_alert_comes_once_when_the_rules_come_to_hold():
    sent = []

    def send(alert) -> bool:
        sent.append(alert)
        return True

    alert, chosen = StrategyAlert(send), Watched("v1", 3, "Flow", rule(flow("delta", ">", "0")))
    alert.watch(chosen)
    bars = [[("SELL", 10, 0)], [("BUY", 10, 5)], [("BUY", 10, 7)], [("SELL", 10, 0)]]
    source = facts(bars)
    for n in range(1, 4):
        end = T0 + (n + 1) * MINUTE
        found = evaluate(chosen.dsl, source, end - 2 * MINUTE, end)
        alert.take(MOCK_INSTRUMENT, chosen, found, end)
        assert alert.checked_ms == end
    (one,) = alert.raised
    assert (one.at_ms, one.delivery, len(sent)) == (T0 + 2 * MINUTE, "sent", 1)
    assert one.title == "SIMULATED XAUUSDT-MOCK: long entry rules met, Flow v3"
    assert "closed at 4000.05" in one.body and "no order was placed" in one.body
    text = one.body.lower()
    assert not [w for w in ("buy now", "guarante", "institution", "will ") if w in text]
    alert.watch(None)
    alert.take(MOCK_INSTRUMENT, chosen, found, T0 + 2 * MINUTE)  # switched off meanwhile
    assert len(alert.raised) == 1


async def test_the_running_feed_checks_each_bar(session_factory, monkeypatch):
    set_alerts(AlertService([]))
    venue = Venue()
    service = orderflow_service.OrderFlowService()
    service.sessions = session_factory
    collector = service.collector = _collector(venue)
    collector.on_minute = service._minutes_over
    chosen = Watched("v1", 1, "Flow", rule(flow("delta", ">", "0")))
    service.strategy.watch(chosen)
    checked = []
    told = service.strategy.take

    def spy(spec, watching, result, end_ms) -> None:
        checked.append((end_ms, [r.long_entry for r in result.results]))
        told(spec, watching, result, end_ms)

    monkeypatch.setattr(service.strategy, "take", spy)
    try:
        await _run(collector, lambda: len(checked) >= 6)
        await asyncio.gather(*service._checks)
    finally:
        set_alerts(None)
    ends = [end for end, _ in checked]
    assert ends == [ends[0] + n * MINUTE for n in range(len(ends))]
    came = [end for end, held in checked if held[-2:] == [False, True]]
    assert [r.at_ms for r in service.strategy.raised] == came
    assert all(r.delivery == "no_channel" for r in service.strategy.raised)

    # After a break several minutes are over at once: the last whole bar is checked, late.
    service.strategy.watch(Watched("v2", 1, "Five", rule(flow("delta"), timeframe="5m")))
    asked = []
    monkeypatch.setattr(service, "check_strategy", lambda end: asked.append(end) or _nothing())
    base = T0 + HOUR
    for before, now in ((3, 4), (4, 7), (7, 9), (9, 10)):
        service._minutes_over(base + before * MINUTE, base + now * MINUTE)
    assert asked == [base + 5 * MINUTE, base + 10 * MINUTE]
    await asyncio.gather(*service._checks)


async def test_a_slow_check_keeps_its_place():
    service, done = orderflow_service.OrderFlowService(), []

    async def check(end: int) -> None:
        await asyncio.sleep(0.05 if end == 1 else 0)
        done.append(end)

    service._check_strategy = check
    await asyncio.gather(*(service.check_strategy(end) for end in (1, 2, 3)))
    assert done == [1, 2, 3]


async def _nothing() -> None:
    return None


def test_a_check_that_fails_does_not_stop_the_feed(caplog):
    service = orderflow_service.OrderFlowService()
    collector = service.collector = _collector(Venue())
    collector.instrument = MOCK_INSTRUMENT
    service.strategy.watch(Watched("v1", 1, "Flow", rule(flow("delta"))))

    def broken():
        raise RuntimeError("no database (test)")

    service.sessions = broken
    asyncio.run(service.check_strategy(int(datetime.now(UTC).timestamp()) // 60 * 60_000))
    assert "could not be checked" in caplog.text and not service.strategy.raised
