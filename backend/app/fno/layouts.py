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

# NSE CM (cash market) UDiFF common bhavcopy, for the heatmap (C-3, D132). Same naming scheme as the
# F&O file above; TradDt is the trading date, PrvsClsgPric the previous close.
CM_UDIFF_BHAVCOPY: Mapping[str, str] = {
    "trade_date": "TradDt",
    "instrument_type": "FinInstrmTp",  # STK for stocks
    "symbol": "TckrSymb",
    "series": "SctySrs",
    "isin": "ISIN",
    "open": "OpnPric",
    "high": "HghPric",
    "low": "LwPric",
    "close": "ClsPric",
    "prev_close": "PrvsClsgPric",
    "volume": "TtlTradgVol",
    "turnover": "TtlTrfVal",
    "trades": "TtlNbOfTxsExctd",
}

# Flattrade's public scrip-master files (checked against the real downloads on 2026-12-04). One
# layout serves the derivative files (Nfo_Index_Derivatives, Nfo_Equity_Derivatives,
# Bfo_Index_Derivatives) and the index lists (NSE_Equity, BSE_Equity). It replaces an earlier map
# taken from the Angel docs (exchange_token, tradingsymbol, name, expiry, strike, tick_size,
# lot_size, instrument_type), which no real file ever matched (LP-02, D119). There is no tick size
# column. Expiry is DD-MMM-YYYY. A future has Optiontype XX and a strike of 0 or -0.01.
SCRIP_MASTER_CSV: Mapping[str, str] = {
    "exchange": "Exchange",
    "token": "Token",
    "lot_size": "Lotsize",
    "name": "Symbol",  # the underlying for a derivative; the index or equity name in a list
    "tradingsymbol": "Tradingsymbol",
    "instrument_type": "Instrument",  # FUTIDX FUTSTK OPTIDX OPTSTK; INDEX, EQ, BE, UNDIND in lists
    "expiry": "Expiry",
    "strike": "Strike",
    "option_type": "Optiontype",  # CE, PE or XX
}


def check_columns(
    headers: list[str], layout: Mapping[str, str], layout_name: str, file_name: str
) -> None:
    missing = [column for column in layout.values() if column not in headers]
    if missing:
        raise ValidationError(
            f"unknown {layout_name} layout",
            details={
                "file": file_name,
                "missing": missing,
                # What the file does start with, cut short: a web page or an error body shows here.
                "found": [h[:40] for h in headers[:12]],
            },
        )
