"""C-3 (D132): NSE CM bhavcopy snapshots, heatmap and movers. Spec docs/16 section 8."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.security import create_access_token
from app.db.models import FnoUnderlying, Instrument, MarketSnapshot, User
from app.live.quotes import QuoteBook
from app.market.snapshots import heatmap, import_snapshot, parse_cm_bhavcopy, read_upload

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
HEADER = (
    "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,"
    "StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,"
    "SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,"
    "Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4"
)


def row(
    symbol: str,
    close: str,
    prev: str,
    *,
    series: str = "EQ",
    kind: str = "STK",
    day: str = "2026-12-24",
    volume: str = "1000",
    turnover: str = "100000.00",
) -> str:
    return (
        f"{day},{day},CM,NSE,{kind},1,INE000000000,{symbol},{series},,,,,{symbol} LTD,"
        f"{prev},{close},{prev},{close},{close},{prev},,,,,{volume},{turnover},10,F1,1,,,,,"
    )


def cm_file(*rows: str) -> str:
    return "\n".join([HEADER, *rows]) + "\n"


SAMPLE = cm_file(
    row("RELIANCE", "1300.00", "1250.00", turnover="9000000.00"),  # +4.00 %
    row("TCS", "3900.00", "4000.00", turnover="8000000.00"),  # -2.50 %
    row("INFY", "1500.00", "1500.00", turnover="7000000.00"),  # 0
    row("TINY", "11.00", "10.00", series="BE", turnover="500.00"),  # +10.00 %
    row("SMEX", "50.00", "40.00", series="SM"),  # skipped series
    row("NIFTYBEES", "280.00", "279.00", kind="ETF"),  # not a stock
)


def test_parses_stock_rows_of_series_eq_and_be_and_counts_the_rest():
    parsed = parse_cm_bhavcopy(SAMPLE, "cm.csv")
    assert parsed.trade_date == date(2026, 12, 24)
    assert [r.symbol for r in parsed.rows] == ["RELIANCE", "TCS", "INFY", "TINY"]
    assert parsed.rows[0].close == Decimal("1300.00") and parsed.rows[0].prev_close == Decimal(
        "1250.00"
    )
    assert parsed.skipped == {"series SM": 1, "not a stock": 1}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (HEADER.replace(",PrvsClsgPric", "") + "\n", "unknown NSE CM bhavcopy layout"),
        (
            cm_file(row("A", "1", "1"), row("B", "1", "1", day="2026-12-23")),
            "more than one trading date",
        ),
        (cm_file(row("A", "1", "1"), row("A", "2", "2")), "line 3: A EQ appears twice"),
        (cm_file(row("A", "abc", "1")), "line 2: ClsPric is not a number"),
        (cm_file(row("A", "1", "1", day="24-12-2026")), "line 2: trade date is not YYYY-MM-DD"),
        (cm_file(row("ETF1", "1", "1", kind="ETF")), "no stock rows"),
    ],
)
def test_refuses_a_file_that_does_not_fit(text: str, message: str):
    with pytest.raises(ValidationError) as exc:
        parse_cm_bhavcopy(text, "cm.csv")
    assert message in exc.value.message


def _zip(members: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in members.items():
            z.writestr(name, text)
    return buf.getvalue()


def test_reads_the_nse_zip_or_the_csv_and_refuses_anything_else():
    assert read_upload(_zip({"BhavCopy_NSE_CM.csv": SAMPLE}), "cm.zip") == SAMPLE
    assert read_upload(SAMPLE.encode(), "cm.csv") == SAMPLE
    with pytest.raises(ValidationError, match="exactly one .csv"):
        read_upload(_zip({"a.csv": SAMPLE, "b.csv": SAMPLE}), "cm.zip")
    with pytest.raises(ValidationError, match="exactly one .csv"):
        read_upload(_zip({"a.exe": "x"}), "cm.zip")
    with pytest.raises(ValidationError, match="send the NSE .zip"):
        read_upload(b"x", "cm.xlsx")


def _stock(db: Session, symbol: str, token: str | None = None) -> Instrument:
    inst = Instrument(
        symbol=symbol, exchange="NSE", segment="EQ", name=f"{symbol} Ltd", instrument_token=token
    )
    db.add(inst)
    db.commit()
    return inst


def test_import_matches_our_stocks_and_a_second_import_replaces_the_date(db: Session):
    _stock(db, "RELIANCE")
    tokened = _stock(db, "TCS", token="11536")
    _stock(db, "TCS")  # an older row without a token loses to the tokened one
    out = import_snapshot(db, parse_cm_bhavcopy(SAMPLE, "cm.csv"), NOW)
    assert out == {
        "trade_date": "2026-12-24",
        "rows": 4,
        "matched": 2,
        "skipped": {"series SM": 1, "not a stock": 1},
    }
    tcs = db.scalar(select(MarketSnapshot).where(MarketSnapshot.symbol == "TCS"))
    assert tcs is not None and tcs.instrument_id == tokened.id
    import_snapshot(db, parse_cm_bhavcopy(cm_file(row("RELIANCE", "1", "1")), "cm.csv"), NOW)
    assert db.scalars(select(MarketSnapshot.symbol)).all() == ["RELIANCE"]


def test_heatmap_breadth_movers_and_universes(db: Session):
    _stock(db, "RELIANCE")
    db.execute(delete(FnoUnderlying))  # the test database starts with the offline sample names
    db.add(FnoUnderlying(key="RELIANCE", kind="stock", segment="NFO"))
    db.add(FnoUnderlying(key="TCS", kind="stock", segment="NFO"))
    db.add(FnoUnderlying(key="NIFTY", kind="index", segment="NFO"))
    db.commit()
    import_snapshot(db, parse_cm_bhavcopy(SAMPLE, "cm.csv"), NOW)

    every = heatmap(db, universe="all")
    assert every["trade_date"] == "2026-12-24" and every["count"] == 4
    assert every["breadth"] == {"advances": 2, "declines": 1, "unchanged": 1}
    tiles = every["tiles"]
    assert [t["symbol"] for t in tiles] == ["RELIANCE", "TCS", "INFY", "TINY"]  # by turnover
    assert tiles[0]["change"] == "50.00" and tiles[0]["change_pct"] == "4.00"
    assert tiles[0]["name"] == "RELIANCE Ltd" and tiles[0]["instrument_id"] is not None
    movers = every["movers"]
    assert [t["symbol"] for t in movers["gainers"]] == ["TINY", "RELIANCE"]
    assert [t["symbol"] for t in movers["losers"]] == ["TCS"]
    assert movers["active"][0]["symbol"] == "RELIANCE"

    fno = heatmap(db, universe="fno")
    assert [t["symbol"] for t in fno["tiles"]] == ["RELIANCE", "TCS"]
    mine = heatmap(db, universe="symbols", symbols=["infy", "nope"])
    assert [t["symbol"] for t in mine["tiles"]] == ["INFY"]
    assert heatmap(db, universe="symbols", symbols=[])["count"] == 0


def test_a_fresh_live_quote_replaces_the_file_price_and_says_so(db: Session):
    inst = _stock(db, "RELIANCE", token="2885")
    import_snapshot(db, parse_cm_bhavcopy(SAMPLE, "cm.csv"), NOW)

    def live(i: Instrument):
        return (Decimal("1287.50"), Decimal("1300.00")) if i.id == inst.id else None

    out = heatmap(db, universe="all", live_price=live)
    reliance = out["tiles"][0]
    assert reliance["live"] is True and reliance["price"] == "1287.50"
    assert reliance["change_pct"] == "-0.96"
    assert out["live"] == 1 and out["breadth"]["declines"] == 2


def test_the_feed_previous_close_is_read_from_the_quote():
    from app.live.feed import Frame

    book = QuoteBook()
    book.apply(
        Frame(kind="tk", exchange="NSE", token="2885", data={"lp": "1287.5", "c": "1300"}), NOW
    )
    quote = book.get("NSE", "2885")
    assert quote is not None and quote.prev_close == Decimal("1300")


def test_empty_when_nothing_was_imported(db: Session):
    out = heatmap(db, universe="fno")
    assert out["trade_date"] is None and out["tiles"] == []
    with pytest.raises(ValidationError, match="unknown universe"):
        heatmap(db, universe="sector")


def test_api_import_is_owner_only_and_feeds_the_heatmap(
    client: TestClient, db: Session, auth_headers: dict[str, str]
):
    viewer = User(email="viewer@local", password_hash="x", role="member")
    db.add(viewer)
    db.commit()
    files = {
        "file": (
            "BhavCopy_NSE_CM_0_0_0_20261224_F_0000.csv.zip",
            _zip({"cm.csv": SAMPLE}),
            "application/zip",
        )
    }
    refused = client.post(
        "/api/v1/market/snapshots",
        files=files,
        headers={"Authorization": f"Bearer {create_access_token(viewer.id)}"},
    )
    assert refused.status_code == 403
    done = client.post("/api/v1/market/snapshots", files=files, headers=auth_headers)
    assert done.status_code == 200, done.text
    assert done.json()["rows"] == 4
    assert client.get("/api/v1/market/snapshots", headers=auth_headers).json() == {
        "dates": [{"trade_date": "2026-12-24", "rows": 4}]
    }
    heat = client.get("/api/v1/market/heatmap?universe=all&limit=2", headers=auth_headers).json()
    assert heat["count"] == 4 and len(heat["tiles"]) == 2
    bad = client.post(
        "/api/v1/market/snapshots",
        headers=auth_headers,
        files={"file": ("cm.csv", b"a,b\n1,2\n", "text/csv")},
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["details"]["missing"][0] == "TradDt"
