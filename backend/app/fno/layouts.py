"""Column maps for user-supplied F&O files. Change a layout here, never inside a parser (D62).

UDIFF_BHAVCOPY is not verified against an NSE sample: the NSE format readme is an .xlsx that could
not be read. A file whose header lacks these names is refused, never guessed.
"""

from __future__ import annotations

from collections.abc import Mapping

from app.core.errors import ValidationError

UDIFF_BHAVCOPY: Mapping[str, str] = {
    "trade_date": "BizDt",
    "instrument_type": "FinInstrmTp",  # IDF, STF (futures); IDO, STO (options)
    "underlying": "TckrSymb",
    "expiry": "XpryDt",
    "strike": "StrkPric",
    "option_type": "OptnTp",  # CE or PE
    "open": "OpnPric",
    "high": "HghPric",
    "low": "LwPric",
    "close": "ClsPric",
    "open_interest": "OpnIntrst",
    "volume": "TtlTradgVol",
    "lot_size": "NewBrdLotQty",
}

# Columns named in the Angel SmartAPI instrument docs ("CSV response columns").
SCRIP_MASTER_CSV: Mapping[str, str] = {
    "token": "exchange_token",
    "tradingsymbol": "tradingsymbol",
    "name": "name",
    "expiry": "expiry",
    "strike": "strike",
    "tick_size": "tick_size",
    "lot_size": "lot_size",
    "instrument_type": "instrument_type",
}


def check_columns(
    headers: list[str], layout: Mapping[str, str], layout_name: str, file_name: str
) -> None:
    missing = [column for column in layout.values() if column not in headers]
    if missing:
        raise ValidationError(
            f"unknown {layout_name} layout",
            details={"file": file_name, "missing": missing},
        )
