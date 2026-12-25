"""The AI analyst (OF-1101): the table of figures, the check of the answer, and the routes. The AI
is a script; nothing here uses the network."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.ai import orderflow_analysis as analyst
from app.ai.contract import AIResponse
from app.core.security import create_access_token
from app.db import base as database
from app.db.models import AICall, User
from app.orderflow import rules, summary
from app.orderflow import service as orderflow_service
from app.orderflow.flow import MINUTE
from app.orderflow.marks import Standing
from app.orderflow.profile import Minutes
from app.orderflow.summary import Fact, NotReadable, build, strategy_facts
from app.orderflow.walls import Kind, Tally
from tests.test_ai import _connect, fake  # noqa: F401  (fixture)
from tests.test_orderflow_recorder import BEGIN, Venue, _collector, _run
from tests.test_orderflow_replay import _at, record
from tests.test_orderflow_rules import GOLD, T0, P, busy, everything, facts, mark, rule
from tests.test_orderflow_walls_api import event
from tests.test_strategy_orderflow import doc, flow, saved

BASE = "/api/v1/orderflow"


def table(source, count: int, timeframe="1m") -> dict[str, Fact]:
    return {f.id: f for f in build(source, timeframe, T0 + count * MINUTE)}


# --- the table ------------------------------------------------------------------------------------


def test_figures_worked_by_hand():
    # Eleven bars of one buy of 1 at 4000.00, then one with 3 bought at 4000.20, 1 sold at 4000.10.
    bars = [[("BUY", 1000, 0)]] * 11 + [[("SELL", 1000, 10), ("BUY", 3000, 20)]]
    near = Standing("BID", P - 20, 50_000, 45, 90)
    far = Standing("BID", P - 100, 90_000, 80, 600)
    marks = [mark(n, near, far, seconds=60 - n) for n in range(12)]
    old = event(Kind.CREATED, side="BID", at_ms=T0)  # the end of the bar before the stretch
    events = [old, event(Kind.WITHDRAWN, side="BID", at_ms=T0 + 5 * MINUTE)]
    events.append(event(Kind.REPLENISHED, side="BID", at_ms=T0 + 12 * MINUTE, changes=Tally()))
    seen = table(facts(bars, marks=marks, events=events), 12)

    def value(id_: str) -> str | None:
        return seen[id_].value

    assert value("price_close") == "4000.20 USDT" and value("price_change") == "0.20 USDT"
    assert value("price_range") == "4000.00 to 4000.20"
    assert seen["bar_0541"].label == "Bar 05:41 to 05:42"
    assert value("bar_0541") == "close 4000.20; volume 4.000, delta 2.000 ounces"
    assert value("delta") == "2.000 ounces" and value("delta_percent") == "50.0 %"
    assert value("cvd_5") == "6.000 ounces" and value("cvd_day") == "13.000 ounces"
    assert seen["cvd_20"].value is None and "20 bars" in seen["cvd_20"].why
    # Each buy at 4000.00 has nothing one row lower; the last bar's stands two rows of ten above.
    assert value("stacked_buy") == "0"
    assert value("book_5") == "0.5" and seen["book_20"].value is None
    assert value("wall_buy") == (
        "50.000 ounces at 3999.80, 0.21 USDT from the middle price, seen for 90 seconds, score 45"
    )
    assert "90.000 ounces at 3999.00" in str(value("wall_buy_strong"))
    assert value("wall_sell") == "none stands"
    assert value("wall_buy_events") == (
        "0 new, 0 reduced by trades, 1 withdrawn, 1 refilled, 0 moved, 0 ended"
        "; the book was seen for 654 of 720 seconds"
    )
    assert value("wall_buy_change") == (
        "15.000 ounces traded, 25.000 ounces withdrawn, 0.000 ounces not known"
        "; the book was seen for 654 of 720 seconds"
    )
    # (11 x 4000.00 + 1 x 4000.10 + 3 x 4000.20) / 15 = 4000.0467
    assert value("vwap_day") == "4000.05, the close is 0.15 USDT above"
    assert value("poc_stretch") == "4000.00 to 4000.09"
    assert value("area_day") == "4000.00 to 4000.09, the close is above it"
    assert value("data_trades") == "12 of the last 12"
    assert value("data_book") == "654 of 720 seconds"  # 60 + 59 + ... + 49
    assert value("data_day") == "yes"


def test_the_table_agrees_with_the_rules():
    source, end = busy(200, 5), T0 + 200 * MINUTE
    dsl = everything()
    seen = {f.id: f for f in build(source, "5m", end)}
    checks = rules.evaluate(everything(timeframe="5m"), source, end - 5 * MINUTE, end)
    by_path = {c.path: c for c in checks.checks(end - 5 * MINUTE)}
    named = dict(rules.orderflow_conditions(everything(timeframe="5m")))
    read = {cond.metric: by_path[path].value for path, cond in named.items()}
    assert str(seen["delta"].value).split()[0] == str(read["delta"])
    assert str(seen["cvd_day"].value).split()[0] == str(read["cvd_session"])
    assert str(seen["cvd_5"].value).split()[0] == str(read["cvd_change"])
    words = strategy_facts(dsl, rules.evaluate(dsl, source, end - 60 * MINUTE, end))
    assert words[0].value == "1m bar that ended at 08:50"
    assert len(words) <= summary.MAX_RULES + 8 and len({f.id for f in words}) == len(words)


def test_missing_trades_are_told_and_a_broken_last_bar_gives_no_reading():
    bars = [[("BUY", 1000, 0), ("SELL", 500, 1)]] * 14
    seen = table(facts(bars, lost={6}), 14)
    assert seen["bar_0536"].value is None and "missing" in seen["bar_0536"].why
    for id_ in ("price_change", "levels_day", "levels_stretch", "cvd_day"):
        assert seen[id_].value is None and seen[id_].why
    assert seen["data_trades"].value == "11 of the last 12"
    assert str(seen["data_day"].value).startswith("no")
    assert seen["wall_buy"].value is None and seen["wall_buy_events"].value is None
    with pytest.raises(NotReadable):
        table(facts(bars, lost={13}), 14)
    with pytest.raises(NotReadable):
        table(rules.Facts(facts([]).spec, Minutes([], open_end=True), {}, []), 5)


def test_what_comes_later_changes_nothing():
    long, short = busy(120, 9), busy(60, 9)
    assert build(long, "1m", T0 + 60 * MINUTE) == build(short, "1m", T0 + 60 * MINUTE)


def test_the_rules_of_a_strategy_are_told_in_words():
    price = {"type": "compare", "left": "close", "op": ">", "right": {"const": "4001"}}
    inner = {"type": "group", "op": "OR", "conditions": [flow("wall_age", side="ASK"), price]}
    stacked = flow("stacked_imbalance")
    dsl = rule(flow("delta", ">", "1"), inner, stacked)
    source = facts([[("BUY", 500, 0)], [("BUY", 3000, 0)]])
    seen = strategy_facts(dsl, rules.evaluate(dsl, source, T0, T0 + 2 * MINUTE))
    assert [(f.label, f.value) for f in seen[1:6]] == [
        ("Long entry rules (all needed)", "not met"),
        ("Long entry rules: Delta is above 1", "met, reading 3.000"),
        ("Long entry rules: any of the next rules", "not met"),
        ("Long entry rules: Age of the nearest wall (wall sell wall, score from any) is above 60",)
        + (None,),
        ("Long entry rules: close is above 4001", "not met, reading 4000.00 against 4001"),
    ]
    assert "not proven" in seen[4].why and "counts as not met" in seen[4].why
    assert seen[6].value == "not met"  # a yes or no figure has no reading
    assert seen[-1].value == "at no bar"


# --- the check of the answer ----------------------------------------------------------------------

FACTS = [
    Fact("delta", "Delta and CVD", "Delta of the last bar", "-5.250 ounces"),
    Fact("close", "Price", "Close of the last bar", "3646.25 USDT"),
    Fact("bar", "Price", "Bar 23:35 to 23:40", "close 3646.25; volume 1,204.5 ounces"),
    Fact("cvd_day", "Delta and CVD", "CVD since 05:30 IST", None, "trades are missing"),
]
ABOUT = {"source": "XAUUSDT", "bars": "the last 12 bars of 5m, up to 23:40 IST"}
GOOD = {
    "observation": "More was sold than bought in the last bar.",
    "supporting_evidence": [{"text": "Delta was -5.250 ounces.", "facts": ["delta"]}],
    "conflicting_evidence": [{"text": "The bar still closed at 3646.25.", "facts": ["close"]}],
    "uncertainty": "The figure of the day is not known.",
    "possible_interpretation": "Selling may have met resting orders.",
    "research_ideas": ["Look at other bars with this delta."],
}


def wrapped(answer: object) -> str:
    return f"<analysis_json>\n{json.dumps(answer)}\n</analysis_json>"


def wrong_with(question: str = "", **changes: object) -> list[str]:
    answer, shape = analyst.parse(wrapped(GOOD | changes))
    assert answer is not None, shape
    return analyst.problems(answer, FACTS, ABOUT, question)


def test_an_answer_from_the_table_passes():
    assert wrong_with() == []
    assert wrong_with(observation="5.25 more ounces were sold between 23:35 and 23:40.") == []
    assert wrong_with(uncertainty="Only 12 bars of 5m were read; volume was 1204.5.") == []


@pytest.mark.parametrize(
    "text",
    [
        "Delta was -5.3 ounces.",  # rounded
        "Delta fell by 12.5 %.",
        "It closed near 3650.",
        "At 23:41 it turned.",
        "About 5.25k ounces were sold.",
        "It closed at -3646.25.",
        "It took 3 bars.",
    ],
)
def test_an_invented_number_is_refused(text):
    for name in ("observation", "uncertainty", "possible_interpretation"):
        assert wrong_with(**{name: text}), text
    assert wrong_with(research_ideas=[text])
    every = ["delta", "close", "bar"]
    assert wrong_with(supporting_evidence=[{"text": text, "facts": every}])


def test_evidence_rests_on_the_figures_it_names():
    def evidence(text: str, *ids: str) -> list[str]:
        return wrong_with(conflicting_evidence=[{"text": text, "facts": list(ids)}])

    assert evidence("It closed at 3646.25.", "close") == []
    assert "not in the figures it names" in evidence("It closed at 3646.25.", "delta")[0]
    assert "no figure volume" in evidence("Volume was high.", "volume")[0]
    assert "proves nothing" in evidence("The day's CVD is low.", "cvd_day")[0]
    # A number of the reader's question may be repeated, but it is no evidence.
    asked = "Why did it stop at 3650?"
    assert wrong_with(asked, observation="Nothing here explains 3650.") == []
    assert wrong_with(asked, supporting_evidence=[{"text": "At 3650.", "facts": ["close"]}])


@pytest.mark.parametrize(
    "text",
    [
        "An institution was buying.",
        "This is not institutional activity.",
        "It looks like spoofing.",
        "An iceberg order sits there.",
        "There is hidden liquidity below.",
        "The price will rise from here.",
        "The price will likely fall.",
        "You should buy the dip.",
        "Go long above the wall.",
        "Sell now.",
        "Place a stop-loss below.",
        "A bounce is guaranteed.",
    ],
)
def test_claims_and_instructions_are_refused(text):
    assert any("may not say" in p for p in wrong_with(possible_interpretation=text))


def test_plain_descriptions_are_not_refused():
    for text in (
        "The sell wall was withdrawn while buyers took part of the buy wall.",
        "The long entry rules are met and the short entry rules are not.",
        "The price moved up although more was sold.",
    ):
        assert wrong_with(observation=text) == []


def test_the_shape_is_fixed():
    assert analyst.parse("no tags")[0] is None
    assert analyst.parse("<analysis_json>{</analysis_json>")[0] is None
    for broken in (
        GOOD | {"advice": "x"},
        GOOD | {"supporting_evidence": []},
        GOOD | {"observation": " "},
        GOOD | {"supporting_evidence": [{"text": "x", "facts": []}]},
        {k: v for k, v in GOOD.items() if k != "uncertainty"},
    ):
        answer, shape = analyst.parse(wrapped(broken))
        assert answer is None and shape
    fenced = f"<analysis_json>```json\n{json.dumps(GOOD)}\n```</analysis_json>"
    assert analyst.parse(fenced)[0] is not None


def test_a_refused_number_is_repaired_once_and_then_not_shown(
    client,
    auth_headers,
    db,
    user,
    fake,  # noqa: F811
):
    bad = GOOD | {"observation": "It fell by 77 %."}
    provider = fake([wrapped(bad), wrapped(GOOD), wrapped(bad), wrapped(bad)])
    _connect(client, auth_headers, model_orderflow_analysis="fake-fast")
    first = analyst.analyse(db, user, facts=FACTS, about=ABOUT, question=" Why? ")
    assert first["outcome"] == "shown" and first["attempts"] == 2
    assert first["answer"]["observation"] == GOOD["observation"]
    assert first["usage"]["calls"] == 2
    asked, repair = provider.requests[:2]
    assert asked.model == "fake-fast" and "Why?" in asked.messages[0].content
    assert '"not_known": "trades are missing"' in asked.messages[0].content
    assert "77" in repair.messages[-1].content
    second = analyst.analyse(db, user, facts=FACTS, about=ABOUT)
    assert second["outcome"] == "rejected" and second["answer"] is None
    assert "77" in second["problems"][0]
    assert {c.use_case for c in db.scalars(select(AICall))} == {"orderflow_analysis"}


def test_a_refusal_and_a_cut_off_answer(client, auth_headers, db, user, fake):  # noqa: F811
    no = AIResponse("", "fake-high", 10, 0, refused=True)
    cut = AIResponse("<analysis_json>{", "fake-high", 10, 9, truncated=True)
    fake([no, cut, cut])
    _connect(client, auth_headers)
    assert analyst.analyse(db, user, facts=FACTS, about=ABOUT)["outcome"] == "refused"
    found = analyst.analyse(db, user, facts=FACTS, about=ABOUT)
    assert found["outcome"] == "rejected" and "cut off" in found["problems"][0]


# --- the routes -----------------------------------------------------------------------------------


async def test_the_routes(client, db, auth_headers, monkeypatch, fake):  # noqa: F811
    venue = Venue()
    collector = _collector(venue)
    service = orderflow_service.OrderFlowService()
    service.collector = collector
    monkeypatch.setattr(orderflow_service, "_service", service)
    url = f"{BASE}/instruments/{GOLD}/analysis"
    assert client.get(url).status_code == 401
    assert client.get(url, headers=auth_headers).status_code == 404
    await _run(collector, lambda: venue.now > BEGIN + 6 * MINUTE)
    provider = fake([wrapped(GOOD | {"supporting_evidence": [{"text": "x", "facts": ["delta"]}]})])
    # The run has ended, so the book is not usable: refused before the AI is asked.
    stale = client.post(url, headers=auth_headers, json={"timeframe": "1m"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "ORDERFLOW_NOT_READABLE"
    assert provider.requests == [] and db.scalars(select(AICall)).all() == []

    monkeypatch.setattr("app.api.orderflow_analysis.live_data", _usable)
    collector.flow._down = False
    mine = saved(client, auth_headers, doc(flow("delta", ">", "0"), timeframe="1m"))
    seen = client.get(f"{url}?timeframe=1m&version_id={mine.version}", headers=auth_headers)
    assert seen.status_code == 200, seen.text
    body = seen.json()
    by_id = {f["id"]: f for f in body["facts"]}
    delta = client.get(f"{BASE}/instruments/{GOLD}/delta?interval=1m", headers=auth_headers).json()
    start = datetime.fromisoformat(body["as_of"]) - timedelta(minutes=1)
    last = next(b for b in delta["bars"] if datetime.fromisoformat(b["time"]) == start)
    assert Decimal(by_id["delta"]["value"].split()[0]) == Decimal(last["delta"])
    assert by_id["rule_1"]["label"] == "Long entry rules: Delta is above 0"
    assert body["mode"] == "LIVE" and "not spot XAUUSD" in body["data_source"]
    assert "made-up test data" in body["data_source"] and len(body["data_quality"]) == 3
    assert "end_ms" not in body and "answer" not in body and provider.requests == []

    ask = {"timeframe": "1m", "question": "What happened?"}
    assert client.post(url, headers=auth_headers, json=ask).status_code == 409  # no AI set up
    _connect(client, auth_headers)
    fresh = GOOD | {
        "supporting_evidence": [{"text": "More of one side.", "facts": ["delta"]}],
        "conflicting_evidence": [],
    }
    provider.script = [wrapped(fresh)]
    answer = client.post(url, headers=auth_headers, json=ask)
    assert answer.status_code == 200, answer.text
    found = answer.json()
    assert found["outcome"] == "shown" and found["answer"]["observation"] == GOOD["observation"]
    sent = provider.requests[-1].messages[0].content
    assert all(f["id"] in sent for f in found["facts"]) and "What happened?" in sent
    assert len(sent) < 12_000 and '"trades"' not in sent  # a table, not events

    member = User(email="m@example.com", password_hash="x", role="member")
    db.add(member)
    db.commit()
    other = {"Authorization": f"Bearer {create_access_token(member.id)}"}
    with_mine = f"{url}?timeframe=1m&version_id={mine.version}"
    assert client.get(with_mine, headers=other).status_code == 404
    for wrong in ({"timeframe": "1d"}, {"question": "x" * 501}, {"extra": 1}):
        assert client.post(url, headers=auth_headers, json=wrong).status_code == 422


def _usable(instrument_id: str):
    from app.api.orderflow_feed import live_data

    source, about = live_data(instrument_id)
    return source, about | {"usable": True, "status": "VALID", "reason": ""}


async def test_a_replay_is_read_up_to_its_clock(
    session_factory,
    db,
    tmp_path,
    client,
    auth_headers,
    monkeypatch,
    fake,  # noqa: F811
):
    from app.core.config import get_settings

    venue = Venue()
    await record(session_factory, tmp_path / "raw", venue, lambda c: venue.now > BEGIN + 4 * MINUTE)
    monkeypatch.setattr(get_settings(), "orderflow_data_dir", str(tmp_path))
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    base = f"{BASE}/replays"
    (day,) = client.get(f"{base}/days", headers=auth_headers).json()["days"]
    body = {k: day[k] for k in ("instrument_id", "from", "to")} | {"at": _at(150_000)}
    fake([wrapped(GOOD | {"supporting_evidence": [{"text": "x", "facts": ["delta"]}],
                          "conflicting_evidence": []})])  # fmt: skip
    _connect(client, auth_headers)
    with client:
        opened = client.post(base, headers=auth_headers, json=body).json()
        url = f"{base}/{opened['id']}/analysis"
        seen = client.get(f"{url}?timeframe=1m", headers=auth_headers)
        assert seen.status_code == 200, seen.text
        assert seen.json()["as_of"][:23] == _at(120_000)[:23]
        assert seen.json()["mode"] == "REPLAY" and "a replay" in seen.json()["data_source"]
        asked = client.post(url, headers=auth_headers, json={"timeframe": "1m"}).json()
        assert asked["outcome"] == "shown" and asked["as_of"] == seen.json()["as_of"]
        client.delete(f"{base}/{opened['id']}", headers=auth_headers)
