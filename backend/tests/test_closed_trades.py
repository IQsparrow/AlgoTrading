"""Closed trades for the Journal: FIFO pairing of fills, exact Decimal money, stable ids."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.core.security import create_access_token
from app.db.models import User
from app.paper.trades import Fill, pair_fills
from tests.test_paper_api import PAPER, _get, _step
from tests.test_signals import _signal, setup  # noqa: F401  (pytest fixture)

T0 = datetime(2026, 1, 5, 4, 0, tzinfo=UTC)


def _fill(seq, side, qty, price, fee="0", minutes=0, instrument="A", reason=""):
    return Fill(
        seq=seq,
        order_id=f"o{seq}",
        deployment_id="d1",
        instrument_id=instrument,
        side=side,
        qty=qty,
        price=Decimal(price),
        fee=Decimal(fee),
        ts=T0 + timedelta(minutes=minutes),
        reason=reason,
    )


def test_a_long_round_trip_is_one_trade_with_both_fees():
    trades, open_lots = pair_fills(
        [
            _fill(1, "BUY", 3, "1368.50", "2.10"),
            _fill(2, "SELL", 3, "1361.90", "2.22", minutes=60, reason="exit rules satisfied"),
        ]
    )
    assert open_lots == []
    (t,) = trades
    assert (t.id, t.direction, t.qty) == ("1-2", "LONG", 3)
    assert t.gross == Decimal("-19.80") and t.costs == Decimal("4.32")
    assert t.net == Decimal("-24.12")
    assert t.exit_reason == "exit rules satisfied"


def test_a_short_gains_when_the_price_falls():
    trades, _ = pair_fills(
        [_fill(1, "SELL", 50, "200", "1"), _fill(2, "BUY", 50, "190", "1", minutes=5)]
    )
    assert trades[0].direction == "SHORT"
    assert trades[0].gross == Decimal("500") and trades[0].net == Decimal("498")


def test_partial_exits_close_the_oldest_lot_first_and_fees_add_up_exactly():
    trades, open_lots = pair_fills(
        [
            _fill(1, "BUY", 10, "100", "1.00"),
            _fill(2, "BUY", 10, "110", "1.00", minutes=1),
            _fill(3, "SELL", 3, "120", "0.10", minutes=2),
            _fill(4, "SELL", 12, "130", "0.40", minutes=3),
        ]
    )
    assert [(t.id, t.qty, t.entry_price) for t in trades] == [
        ("1-3", 3, Decimal("100")),
        ("1-4", 7, Decimal("100")),
        ("2-4", 5, Decimal("110")),
    ]
    assert sum(t.costs for t in trades) == Decimal("2.00")  # 1.00 + 0.50 of lot 2 + 0.10 + 0.40
    assert [(o.direction, o.qty, o.entry_price) for o in open_lots] == [
        ("LONG", 5, Decimal("110"))
    ]


def test_a_fill_larger_than_the_position_flips_it():
    trades, open_lots = pair_fills(
        [_fill(1, "BUY", 5, "100"), _fill(2, "SELL", 8, "105", minutes=1)]
    )
    assert [(t.direction, t.qty) for t in trades] == [("LONG", 5)]
    assert [(o.direction, o.qty) for o in open_lots] == [("SHORT", 3)]


def test_instruments_are_paired_separately_and_order_of_input_does_not_matter():
    fills = [
        _fill(2, "SELL", 1, "11", minutes=2, instrument="B"),
        _fill(1, "BUY", 1, "10", minutes=1, instrument="A"),
    ]
    trades, open_lots = pair_fills(fills)
    assert trades == [] and len(open_lots) == 2


def _closed(client, headers, account_id, query=""):
    return _get(client, headers, f"/accounts/{account_id}/trades{query}")


def test_the_route_returns_the_trade_the_ledger_agrees_with(
    client, auth_headers, setup  # noqa: F811
):
    bars, dep_id, account_id = setup["bars"], setup["dep"]["id"], setup["account_id"]
    _signal(client, auth_headers, dep_id, "ENTER_LONG", bars[4].ts + timedelta(minutes=1))
    _signal(client, auth_headers, dep_id, "EXIT", bars[8].ts + timedelta(minutes=1))
    _step(client, auth_headers, dep_id)

    body = _closed(client, auth_headers, account_id)
    assert body["total"] >= 1 and body["truncated"] is False
    first = body["items"][-1]  # newest first, so the outside-signal trade is last
    assert first["direction"] == "LONG" and first["deployment_id"] == dep_id
    assert first["instrument"]["symbol"]
    assert first["entry_ts"].startswith(bars[5].ts.isoformat()[:16])
    assert first["exit_ts"].startswith(bars[9].ts.isoformat()[:16])
    gross = (Decimal(first["exit_price"]) - Decimal(first["entry_price"])) * first["qty"]
    assert Decimal(first["gross"]) == gross
    assert Decimal(first["net"]) == gross - Decimal(first["costs"])

    account = _get(client, auth_headers, f"/accounts/{account_id}")
    if not body["open"]:  # with nothing open, cash moved by exactly the net of all trades
        moved = sum(Decimal(t["net"]) for t in body["items"])
        assert Decimal(account["cash"]) - Decimal(account["capital"]) == moved

    assert _closed(client, auth_headers, account_id)["items"] == body["items"]  # stable ids


def test_the_window_filters_on_exit_time_and_limit_truncates(
    client, auth_headers, setup  # noqa: F811
):
    bars, dep_id, account_id = setup["bars"], setup["dep"]["id"], setup["account_id"]
    _signal(client, auth_headers, dep_id, "ENTER_LONG", bars[4].ts + timedelta(minutes=1))
    _signal(client, auth_headers, dep_id, "EXIT", bars[8].ts + timedelta(minutes=1))
    _step(client, auth_headers, dep_id)
    everything = _closed(client, auth_headers, account_id)
    exit_ts = datetime.fromisoformat(everything["items"][-1]["exit_ts"])

    after = (exit_ts + timedelta(seconds=1)).isoformat().replace("+", "%2B")
    later = _closed(client, auth_headers, account_id, f"?from={after}")
    assert later["total"] == everything["total"] - 1
    until = _closed(client, auth_headers, account_id, f"?to={after}")
    assert [t["id"] for t in until["items"]] == [everything["items"][-1]["id"]]
    if everything["total"] > 1:
        one = _closed(client, auth_headers, account_id, "?limit=1")
        assert len(one["items"]) == 1 and one["truncated"] is True
    assert client.get(
        f"{PAPER}/accounts/{account_id}/trades?limit=0", headers=auth_headers
    ).status_code == 422


def test_another_user_cannot_read_the_trades(client, auth_headers, setup, db):  # noqa: F811
    other = User(email="other-trades@example.com", password_hash="x")
    db.add(other)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    r = client.get(f"{PAPER}/accounts/{setup['account_id']}/trades", headers=headers)
    assert r.status_code == 404
