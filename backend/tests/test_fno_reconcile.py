"""F&O reconciliation. Shorts, margin release, and reported mismatches. Never a silent
correction."""

from __future__ import annotations

from decimal import Decimal

from app.paper.reconcile import ExecRow, LedgerRow, PositionRow, reconcile

CAPITAL = Decimal("100000")


def D(value) -> Decimal:
    return Decimal(str(value))


def _check(report, name):
    return next(c for c in report["checks"] if c["name"] == name)


def test_a_short_round_trip_reconciles():
    execs = [
        ExecRow(1, "I1", "SELL", 10, D("100"), D("1")),
        ExecRow(2, "I1", "BUY", 10, D("90"), D("1")),
    ]
    # Sell adds 1000 - 1, cover subtracts 900 + 1. Cash = 100000 + 999 - 901 = 100098.
    ledger = [
        LedgerRow(1, "ADJUST", CAPITAL, CAPITAL),
        LedgerRow(2, "TRADE", D("1000"), D("101000")),
        LedgerRow(3, "FEE", D("-1"), D("100999")),
        LedgerRow(4, "TRADE", D("-900"), D("100099")),
        LedgerRow(5, "FEE", D("-1"), D("100098")),
    ]
    positions = [PositionRow("I1", 0, D("0"), D("98"))]
    report = reconcile(execs, ledger, positions, CAPITAL)
    assert report["status"] == "OK"
    assert report["cash"]["expected"] == "100098"


def test_margin_block_and_release_net_to_zero_when_flat():
    execs = [
        ExecRow(1, "F1", "BUY", 50, D("100"), D("20"), margin=D("500"), cash_model="margin"),
        ExecRow(2, "F1", "SELL", 50, D("100"), D("20"), margin=D("500"), cash_model="margin"),
    ]
    ledger = [
        LedgerRow(1, "ADJUST", CAPITAL, CAPITAL),
        LedgerRow(2, "MARGIN_BLOCK", D("-500"), D("99500")),
        LedgerRow(3, "FEE", D("-20"), D("99480")),
        LedgerRow(4, "MARGIN_RELEASE", D("500"), D("99980")),
        LedgerRow(5, "TRADE", D("0"), D("99980")),
        LedgerRow(6, "FEE", D("-20"), D("99960")),
    ]
    positions = [PositionRow("F1", 0, D("0"), D("-40"))]
    report = reconcile(execs, ledger, positions, CAPITAL)
    assert _check(report, "margin_released_when_flat")["ok"] is True
    assert report["status"] == "OK"


def test_a_mismatch_is_reported_and_not_corrected():
    execs = [
        ExecRow(1, "F1", "BUY", 50, D("100"), D("20"), margin=D("500"), cash_model="margin"),
        ExecRow(2, "F1", "SELL", 50, D("100"), D("20"), margin=D("500"), cash_model="margin"),
    ]
    ledger = [
        LedgerRow(1, "ADJUST", CAPITAL, CAPITAL),
        LedgerRow(2, "MARGIN_BLOCK", D("-500"), D("99500")),
        LedgerRow(3, "FEE", D("-20"), D("99480")),
    ]
    report = reconcile(execs, ledger, [], CAPITAL)
    assert report["status"] == "MISMATCH"
    assert _check(report, "margin_released_when_flat")["ok"] is False
    assert _check(report, "positions_match_executions")["ok"] is False
