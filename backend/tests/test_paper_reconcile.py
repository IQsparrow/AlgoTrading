"""Paper reconciliation (M6, D48). Pure: rebuilds positions and cash, reports mismatches,
never corrects."""

from __future__ import annotations

from decimal import Decimal

from app.paper.reconcile import ExecRow, LedgerRow, PositionRow, reconcile

CAPITAL = Decimal("100000")


def D(value) -> Decimal:
    return Decimal(str(value))


def _round_trip():
    """Buy 10 @ 100 (fee 1), sell 10 @ 110 (fee 1). Realized = 1100 - 1 - 1001 = 98; cash =
    100098."""
    execs = [
        ExecRow(seq=1, instrument_id="I1", side="BUY", qty=10, price=D("100"), fee=D("1")),
        ExecRow(seq=2, instrument_id="I1", side="SELL", qty=10, price=D("110"), fee=D("1")),
    ]
    ledger = [
        LedgerRow(seq=1, entry_type="ADJUST", amount=CAPITAL, balance_after=CAPITAL),
        LedgerRow(seq=2, entry_type="TRADE", amount=D("-1000"), balance_after=D("99000")),
        LedgerRow(seq=3, entry_type="FEE", amount=D("-1"), balance_after=D("98999")),
        LedgerRow(seq=4, entry_type="TRADE", amount=D("1100"), balance_after=D("100099")),
        LedgerRow(seq=5, entry_type="FEE", amount=D("-1"), balance_after=D("100098")),
    ]
    positions = [PositionRow(instrument_id="I1", net_qty=0, avg_price=D("0"), realized_pnl=D("98"))]
    return execs, ledger, positions


def _check(report, name):
    return next(c for c in report["checks"] if c["name"] == name)


def test_a_consistent_closed_round_trip_reconciles():
    execs, ledger, positions = _round_trip()
    report = reconcile(execs, ledger, positions, CAPITAL)
    assert report["status"] == "OK"
    assert report["cash"] == {"ledger": "100098", "expected": "100098"}
    assert all(c["ok"] for c in report["checks"])


def test_an_open_position_reconciles_against_its_average_price():
    execs = [ExecRow(seq=1, instrument_id="I1", side="BUY", qty=10, price=D("100"), fee=D("1"))]
    ledger = [
        LedgerRow(seq=1, entry_type="ADJUST", amount=CAPITAL, balance_after=CAPITAL),
        LedgerRow(seq=2, entry_type="TRADE", amount=D("-1000"), balance_after=D("99000")),
        LedgerRow(seq=3, entry_type="FEE", amount=D("-1"), balance_after=D("98999")),
    ]
    positions = [
        PositionRow(instrument_id="I1", net_qty=10, avg_price=D("100"), realized_pnl=D("0"))
    ]
    report = reconcile(execs, ledger, positions, CAPITAL)
    assert report["status"] == "OK"


def test_a_stored_realized_pnl_that_disagrees_is_reported_not_corrected():
    execs, ledger, _ = _round_trip()
    stored = [PositionRow(instrument_id="I1", net_qty=0, avg_price=D("0"), realized_pnl=D("99"))]
    report = reconcile(execs, ledger, stored, CAPITAL)
    assert report["status"] == "MISMATCH"
    assert _check(report, "positions_match_executions")["ok"] is False
    assert "I1" in _check(report, "positions_match_executions")["detail"]


def test_a_tampered_ledger_balance_breaks_the_chain():
    execs, ledger, positions = _round_trip()
    ledger[2] = LedgerRow(seq=3, entry_type="FEE", amount=D("-1"), balance_after=D("98990"))
    report = reconcile(execs, ledger, positions, CAPITAL)
    assert report["status"] == "MISMATCH"
    assert _check(report, "ledger_chain")["ok"] is False


def test_a_position_missing_from_storage_is_reported():
    execs = [ExecRow(seq=1, instrument_id="I1", side="BUY", qty=10, price=D("100"), fee=D("1"))]
    ledger = [
        LedgerRow(seq=1, entry_type="ADJUST", amount=CAPITAL, balance_after=CAPITAL),
        LedgerRow(seq=2, entry_type="TRADE", amount=D("-1000"), balance_after=D("99000")),
        LedgerRow(seq=3, entry_type="FEE", amount=D("-1"), balance_after=D("98999")),
    ]
    report = reconcile(execs, ledger, [], CAPITAL)
    assert report["status"] == "MISMATCH"
    assert _check(report, "positions_match_executions")["ok"] is False


def test_a_partial_exit_is_flagged_as_an_execution_issue():
    execs = [
        ExecRow(seq=1, instrument_id="I1", side="BUY", qty=10, price=D("100"), fee=D("1")),
        ExecRow(seq=2, instrument_id="I1", side="SELL", qty=4, price=D("110"), fee=D("1")),
    ]
    report = reconcile(execs, [], [], CAPITAL)
    assert _check(report, "executions_consistent")["ok"] is False
