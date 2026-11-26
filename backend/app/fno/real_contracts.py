"""Real F&O contracts: symbol form, source labels, and the rule that real and synthetic data are
never mixed in one series (D63)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Final, Protocol

BHAVCOPY_SOURCE: Final = "nse_bhavcopy"
SCRIP_MASTER_SOURCE: Final = "scrip_master"  # instrument origin and snapshot source
SCRIP_MASTER_LOT_SOURCE: Final = "SCRIP_MASTER"  # InstrumentLotSize.source (CHECK-constrained)
REAL_SOURCES: Final = frozenset({BHAVCOPY_SOURCE, SCRIP_MASTER_SOURCE})
SYNTHETIC_SOURCE: Final = "synthetic"
BHAVCOPY_ADAPTER: Final = "bhavcopy"
REAL_LIVE_SOURCE: Final = "flattrade_live"  # the live NIFTY/BANKNIFTY index fed by ticks (D82)


class _Contract(Protocol):
    segment: str
    data_source: str
    symbol: str


def real_contract_symbol(
    underlying: str,
    kind: str,
    expiry: date,
    strike: Decimal | None = None,
    option_type: str | None = None,
) -> str:
    """NIFTY-FUT-2026-11-26 or NIFTY-OPT-2026-11-26-24000-CE. Synthetic symbols carry -FUT-M- or
    -FUT-W-, so the two forms cannot collide."""
    base = f"{underlying}-{kind}-{expiry.isoformat()}"
    if kind == "FUT":
        return base
    if strike is None or option_type not in ("CE", "PE"):
        raise ValueError("an option needs a strike and CE or PE")
    return f"{base}-{format(strike.normalize(), 'f')}-{option_type}"


def is_real_fno(instrument: _Contract) -> bool:
    return instrument.segment in ("FUT", "OPT") and instrument.data_source in REAL_SOURCES


def is_synthetic_fno(instrument: _Contract) -> bool:
    return instrument.segment in ("FUT", "OPT") and instrument.data_source == SYNTHETIC_SOURCE


def mixing_refusal(instrument: _Contract, adapter_name: str) -> str | None:
    """Reason this adapter may not write bars to this F&O instrument, or None when allowed."""
    if is_real_fno(instrument) and adapter_name == SYNTHETIC_SOURCE:
        return f"{instrument.symbol} is real; synthetic bars are not written to it (D63)"
    if is_synthetic_fno(instrument) and adapter_name != SYNTHETIC_SOURCE:
        return f"{instrument.symbol} is synthetic; real bars are not written to it (D63)"
    return None
