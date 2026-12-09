"""F&O underlyings and indices from the broker's contract files (D119, Task I-1).

The fixtures are small files in the real layout (Exchange,Token,Lotsize,Symbol,Tradingsymbol,
Instrument,Expiry,Strike,Optiontype) with real names and values; the real files were checked
separately (docs/19, LP-02 result).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import fno as fno_api
from app.core.errors import ValidationError
from app.db.models import (
    FnoMasterImport,
    FnoUnderlying,
    Instrument,
    InstrumentLotSize,
)
from app.fno import master_files
from app.fno.catalog import lot_on
from app.fno.indices import import_index_list, index_tradable
from app.fno.margin import margin_model_from_config
from app.fno.master_files import KIND_BY_NAME, FileRefused, import_file, refresh_all
from app.fno.master_files import download as real_download
from app.fno.rates import margin_pct
from app.fno.scrip_master import import_scrip_master, parse_index_list, parse_scrip_master
from app.fno.underlyings import (
    config_lot_size,
    derive_strike_step,
    get_underlying,
    link_spots,
    lot_sizes_by_expiry,
    require_sample_for_synthetic,
    require_strike_step,
    require_underlying,
    resolve_underlying,
    sync_underlyings,
    underlying_strike_step,
)
from app.live.master import live_index_instrument, nse_venue

FIXTURES = Path(__file__).parent / "fixtures" / "fno"
DAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 4, 0, tzinfo=UTC)
HEADER = "Exchange,Token,Lotsize,Symbol,Tradingsymbol,Instrument,Expiry,Strike,Optiontype\n"


def text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def load(db: Session, kind: str, name: str, day: date = DAY) -> FnoMasterImport:
    data = (FIXTURES / name).read_bytes()
    return import_file(db, KIND_BY_NAME[kind], data, trigger="manual", now=NOW, snapshot_date=day)


def load_all(db: Session) -> None:
    load(db, "nfo_index", "nfo_index_sample.csv")
    load(db, "nfo_stock", "nfo_stock_sample.csv")
    load(db, "bfo_index", "bfo_index_sample.csv")
    load(db, "nse_list", "nse_list_sample.csv")
    load(db, "bse_list", "bse_list_sample.csv")


# ------------------------------------------------------------------ file parsing


def test_the_nse_index_file_is_read_in_the_real_layout():
    parsed = parse_scrip_master(text("nfo_index_sample.csv"), "nfo")
    assert parsed.kind == "nfo_index" and parsed.rejected == 0 and parsed.ignored == 0
    assert parsed.underlyings == {"NIFTY", "BANKNIFTY", "MIDCPNIFTY"}
    fut = next(r for r in parsed.rows if r.symbol == "NIFTY-FUT-2026-12-29")
    assert (fut.lot_size, fut.token, fut.exchange, fut.venue) == (65, "35001", "NSE", "NFO")
    assert fut.strike is None  # the file's -0.01 on a future is not a strike


def test_the_stock_file_keeps_names_that_are_not_letters_and_digits():
    parsed = parse_scrip_master(text("nfo_stock_sample.csv"), "stock")
    assert parsed.kind == "nfo_stock"
    assert {"M&M", "BAJAJ-AUTO", "RELIANCE", "HDFCBANK"} == parsed.underlyings


def test_the_bse_file_is_stored_on_the_bse_exchange_and_traded_on_bfo():
    parsed = parse_scrip_master(text("bfo_index_sample.csv"), "bfo")
    assert parsed.kind == "bfo_index"
    assert {r.exchange for r in parsed.rows} == {"BSE"}
    assert {r.venue for r in parsed.rows} == {"BFO"}
    fut = next(r for r in parsed.rows if r.kind == "FUT" and r.underlying == "SENSEX")
    assert fut.strike is None  # BFO futures carry strike 0


def test_a_file_that_mixes_stock_and_index_derivatives_is_refused():
    mixed = text("nfo_index_sample.csv") + text("nfo_stock_sample.csv").split("\n", 1)[1]
    with pytest.raises(ValidationError) as exc:
        parse_scrip_master(mixed, "mixed")
    assert "mixes" in exc.value.message


def test_bad_rows_are_counted_and_the_good_ones_kept():
    body = (
        HEADER
        + "NFO,1,50,NIFTY,NIFTY26DECFUT,FUTIDX,29-DEC-2026,-0.01,XX\n"
        + "NFO,abc,50,NIFTY,NIFTY26JANFUT,FUTIDX,25-JAN-2027,-0.01,XX\n"  # token is not digits
        + "NFO,3,0,NIFTY,NIFTY26FEBFUT,FUTIDX,23-FEB-2027,-0.01,XX\n"  # no lot size
        + "NFO,4,50,NIFTY,NIFTY26MARC1CE,OPTIDX,30-MAR-2027,0,CE\n"  # option with no strike
        + "NFO,5,50,NIFTY,NIFTY26APRFUT,FUTIDX,31-13-2027,-0.01,XX\n"  # no such date
        + "NFO,6,50,NIFTY,OTHER26DECFUT,FUTIDX,29-DEC-2026,-0.01,XX\n"  # name does not match
    )
    parsed = parse_scrip_master(body, "odd")
    assert len(parsed.rows) == 1 and parsed.rejected == 5
    assert sum(parsed.rejected_by.values()) == 5


def test_the_nse_index_list_gives_indices_with_tokens_and_the_f_and_o_stocks():
    parsed = parse_index_list(text("nse_list_sample.csv"), "nse list", "NSE")
    symbols = [i.symbol for i in parsed.indices]
    assert symbols == [
        "NIFTY",
        "BANKNIFTY",
        "FINNIFTY",
        "NIFTY MID SELECT",
        "INDIAVIX",
        "Nifty IT",
        "INDEX1 NSETEST",
    ]
    nifty = parsed.indices[0]
    assert (nifty.token, nifty.name) == ("26000", "Nifty 50")
    assert parsed.duplicates == ["Nifty IT"]  # listed twice: the first is kept, the repeat reported
    assert set(parsed.equities) == {"RELIANCE", "TCS"}  # the BE series is not an equity here
    assert parsed.equities["RELIANCE"].token == "2885"


def test_the_bse_index_list_reads_index_rows_only_and_skips_null_rows():
    parsed = parse_index_list(text("bse_list_sample.csv"), "bse list", "BSE")
    assert [(i.symbol, i.token) for i in parsed.indices] == [("SENSEX", "1"), ("BANKEX", "12")]
    assert parsed.equities == {}


def test_a_list_with_another_layout_is_refused_with_what_was_found():
    with pytest.raises(ValidationError) as exc:
        parse_index_list("symbol,name\nNIFTY,Nifty 50\n", "odd", "NSE")
    assert exc.value.details["found"] == ["symbol", "name"]
    assert "Token" in exc.value.details["missing"]


# ------------------------------------------------------------------ underlyings


def test_underlyings_are_created_from_the_file_with_expiries_from_the_contracts(db: Session):
    log = load(db, "nfo_index", "nfo_index_sample.csv")
    assert log.status == "ok" and log.counts_json["rows"] == 17
    nifty = get_underlying(db, "NIFTY")
    assert nifty is not None
    assert nifty.source == "scrip_master" and nifty.segment == "NFO" and nifty.kind == "index"
    # The expiries are the ones a listed contract has, not a weekday rule.
    assert nifty.expiries == {
        "FUT": ["2026-12-29", "2027-01-25"],
        "OPT": ["2026-12-08", "2026-12-29"],
    }
    assert nifty.first_seen == DAY and nifty.last_seen == DAY
    midcp = get_underlying(db, "MIDCPNIFTY")
    assert midcp is not None and midcp.active and midcp.sample is False


def test_the_strike_step_comes_from_the_listed_strikes_of_the_nearest_expiry(db: Session):
    load(db, "nfo_index", "nfo_index_sample.csv")
    load(db, "bfo_index", "bfo_index_sample.csv")
    steps = {
        k: db.scalar(select(FnoUnderlying.strike_step).where(FnoUnderlying.key == k))
        for k in ("NIFTY", "BANKNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX")
    }
    assert steps == {
        "NIFTY": Decimal("50"),  # 24000, 24050, 24100, 24150 and one far strike
        "BANKNIFTY": Decimal("100"),
        "MIDCPNIFTY": Decimal("25"),
        "SENSEX": Decimal("100"),
        "BANKEX": None,  # futures only: no options, no step, nothing guessed
    }


def test_a_tie_between_two_gaps_takes_the_smaller_one():
    rows = parse_scrip_master(
        HEADER
        + "NFO,1,1,AAA,AAA26DEC100CE,OPTIDX,29-DEC-2026,100,CE\n"
        + "NFO,2,1,AAA,AAA26DEC110CE,OPTIDX,29-DEC-2026,110,CE\n"
        + "NFO,3,1,AAA,AAA26DEC130CE,OPTIDX,29-DEC-2026,130,CE\n"
        + "NFO,4,1,AAA,AAA26DEC140CE,OPTIDX,29-DEC-2026,140,CE\n",
        "x",
    ).rows
    assert derive_strike_step(rows) == Decimal("10")


def test_off_grid_strikes_near_the_money_do_not_hide_the_grid():
    # INFY's real chain: a grid of 20 with extra strikes 6 below the grid near the money.
    grid = [*range(1000, 1400, 40), *range(1400, 1800, 20), *range(1800, 2200, 40)]
    strikes = sorted({*grid, *(s - 6 for s in range(1500, 1700, 20))})
    body = HEADER + "".join(
        f"NFO,{i},1,AAA,AAA26DEC{s}CE,OPTIDX,29-DEC-2026,{s},CE\n" for i, s in enumerate(strikes, 1)
    )
    assert derive_strike_step(parse_scrip_master(body, "x").rows) == Decimal("20")


def test_fewer_than_three_strikes_give_no_step():
    rows = parse_scrip_master(
        HEADER
        + "NFO,1,1,AAA,AAA26DEC100CE,OPTIDX,29-DEC-2026,100,CE\n"
        + "NFO,2,1,AAA,AAA26DEC110CE,OPTIDX,29-DEC-2026,110,CE\n",
        "x",
    ).rows
    assert derive_strike_step(rows) is None


def test_an_underlying_missing_from_a_complete_file_turns_inactive_and_comes_back(db: Session):
    load(db, "nfo_index", "nfo_index_sample.csv")
    without = "\n".join(
        line for line in text("nfo_index_sample.csv").splitlines() if ",MIDCPNIFTY," not in line
    )
    data = (without + "\n").encode()
    log = import_file(
        db,
        KIND_BY_NAME["nfo_index"],
        data,
        trigger="daily",
        now=NOW,
        snapshot_date=date(2026, 12, 5),
    )
    assert log.status == "ok" and log.counts_json["underlyings_deactivated"] == 1
    midcp = get_underlying(db, "MIDCPNIFTY")
    assert midcp is not None and midcp.active is False  # kept, not deleted
    contract = db.scalar(select(Instrument).where(Instrument.symbol == "MIDCPNIFTY-FUT-2026-12-29"))
    assert contract is not None and contract.active is False
    assert resolve_underlying(db, "MIDCPNIFTY", active_only=True) is None
    assert resolve_underlying(db, "MIDCPNIFTY") == "MIDCPNIFTY"
    with pytest.raises(ValidationError):
        require_underlying(db, "MIDCPNIFTY")
    again = import_file(
        db,
        KIND_BY_NAME["nfo_index"],
        text("nfo_index_sample.csv").encode(),
        trigger="daily",
        now=NOW,
        snapshot_date=date(2026, 12, 6),
    )
    assert again.counts_json["underlyings_reactivated"] == 1
    assert require_underlying(db, "MIDCPNIFTY").active is True


def test_the_offline_sample_is_never_deactivated_by_a_file_that_does_not_list_it(db: Session):
    load(db, "nfo_stock", "nfo_stock_sample.csv")
    tcs = get_underlying(db, "TCS")
    assert tcs is not None and tcs.active and tcs.source == "synthetic_sample" and tcs.sample
    assert get_underlying(db, "RELIANCE").source == "scrip_master"  # listed: now from the file
    assert get_underlying(db, "RELIANCE").sample is True  # still has the synthetic series


def test_one_name_on_two_segments_is_refused_and_leaves_the_data_alone(db: Session):
    load(db, "nfo_index", "nfo_index_sample.csv")
    clash = HEADER + "BFO,9,20,NIFTY,NIFTY26DECFUT,FUTIDX,29-DEC-2026,0,\n"
    log = import_file(
        db, KIND_BY_NAME["bfo_index"], clash.encode(), trigger="manual", now=NOW, snapshot_date=DAY
    )
    assert log.status == "failed" and "two segments" in log.reason
    assert get_underlying(db, "NIFTY").segment == "NFO"


def test_a_lot_size_is_per_future_expiry_and_history_rules_are_unchanged(db: Session):
    load(db, "nfo_stock", "nfo_stock_sample.csv")
    lots = lot_sizes_by_expiry(db, "HDFCBANK", DAY)
    assert lots == [
        {"expiry": "2026-12-29", "lot_size": 750},
        {"expiry": "2027-01-25", "lot_size": 650},
    ]
    near = db.scalar(select(Instrument.id).where(Instrument.symbol == "HDFCBANK-FUT-2026-12-29"))
    assert lot_on(db, "HDFCBANK", DAY, near) == 750
    # A later file with a new lot is dated at its own snapshot; the past does not move.
    changed = text("nfo_stock_sample.csv").replace("NFO,51001,750,", "NFO,51001,800,")
    import_file(
        db,
        KIND_BY_NAME["nfo_stock"],
        changed.encode(),
        trigger="daily",
        now=NOW,
        snapshot_date=date(2026, 12, 11),
    )
    assert lot_on(db, "HDFCBANK", date(2026, 12, 10), near) == 750
    assert lot_on(db, "HDFCBANK", date(2026, 12, 11), near) == 800
    rows = db.scalars(
        select(InstrumentLotSize).where(InstrumentLotSize.instrument_id == near)
    ).all()
    assert len(rows) == 2


def test_an_older_snapshot_than_the_lot_history_is_still_refused(db: Session):
    load(db, "nfo_stock", "nfo_stock_sample.csv", day=date(2026, 12, 11))
    log = load(db, "nfo_stock", "nfo_stock_sample.csv", day=DAY)
    assert log.status == "failed" and "older" in log.reason


def test_an_unknown_underlying_fails_closed_everywhere(db: Session):
    load(db, "nfo_index", "nfo_index_sample.csv")
    assert resolve_underlying(db, "NOPE") is None
    with pytest.raises(ValidationError):
        require_underlying(db, "NOPE")
    assert underlying_strike_step(db, "NOPE") is None
    with pytest.raises(ValidationError):
        require_strike_step(db, "NOPE")
    with pytest.raises(ValidationError):
        require_sample_for_synthetic(db, "MIDCPNIFTY")  # real, but there is no synthetic series
    require_sample_for_synthetic(db, "NIFTY")  # the offline sample keeps its synthetic data


def test_the_sample_keeps_its_placeholders_and_a_real_name_never_uses_them(db: Session):
    assert str(underlying_strike_step(db, "NIFTY")) == "50"  # placeholder until a file is loaded
    assert config_lot_size(db, "NIFTY", data_source="synthetic") == 50
    load(db, "nfo_index", "nfo_index_sample.csv")
    assert config_lot_size(db, "NIFTY") == 65  # real: the listed lot, never the placeholder
    assert config_lot_size(db, "NIFTY", data_source="synthetic") == 50  # explicit offline run
    assert config_lot_size(db, "MIDCPNIFTY") == 120  # real: the listed contract's own lot
    with pytest.raises(ValidationError):
        config_lot_size(db, "NOPE")


def test_names_are_matched_by_alias_without_a_hard_coded_list(db: Session):
    load(db, "nfo_index", "nfo_index_sample.csv")
    load(db, "nse_list", "nse_list_sample.csv")
    assert resolve_underlying(db, "nifty 50") == "NIFTY"
    assert resolve_underlying(db, " Nifty Bank ") == "BANKNIFTY"
    assert resolve_underlying(db, "NIFTY MID SELECT") == "MIDCPNIFTY"


def test_an_underlying_in_two_files_of_the_same_kind_is_not_duplicated(db: Session):
    load(db, "nfo_index", "nfo_index_sample.csv")
    load(db, "nfo_index", "nfo_index_sample.csv", day=date(2026, 12, 5))
    assert db.scalar(select(func.count()).where(FnoUnderlying.key == "NIFTY")) == 1


# ------------------------------------------------------------------ indices


def test_indices_come_from_the_list_with_tokens_and_a_tradable_flag(db: Session):
    log = load(db, "nse_list", "nse_list_sample.csv")
    assert log.status == "ok" and log.counts_json["indices_created"] == 7
    rows = {i.symbol: i for i in db.scalars(select(Instrument).where(Instrument.segment == "IDX"))}
    assert rows["NIFTY"].instrument_token == "26000" and rows["NIFTY"].name == "Nifty 50"
    assert rows["INDIAVIX"].tradable is False
    assert rows["INDEX1 NSETEST"].tradable is False
    assert rows["BANKNIFTY"].tradable is True and rows["Nifty IT".upper()].tradable is True
    assert not index_tradable("INDIAVIX", "India VIX")


def test_the_ten_placeholder_indices_are_adopted_not_duplicated(db: Session):
    for symbol in ("NIFTY 50", "NIFTY FIN SERVICE", "NIFTY MIDCAP SELECT"):
        db.add(Instrument(symbol=symbol, exchange="NSE", segment="IDX", name=symbol, lot_size=1))
    db.commit()
    load(db, "nse_list", "nse_list_sample.csv")
    symbols = list(db.scalars(select(Instrument.symbol).where(Instrument.segment == "IDX")))
    assert len(symbols) == len(set(symbols)) == 7
    nifty = db.scalar(select(Instrument).where(Instrument.symbol == "NIFTY 50"))
    assert nifty.instrument_token == "26000" and nifty.underlying_symbol == "NIFTY"
    fin = db.scalar(select(Instrument).where(Instrument.symbol == "NIFTY FIN SERVICE"))
    assert fin.instrument_token == "26037" and fin.underlying_symbol == "FINNIFTY"


def test_the_bse_list_adds_the_bse_indices_and_the_nse_ones_are_not_touched(db: Session):
    load(db, "nse_list", "nse_list_sample.csv")
    load(db, "bse_list", "bse_list_sample.csv")
    sensex = db.scalar(select(Instrument).where(Instrument.symbol == "SENSEX"))
    assert sensex.exchange == "BSE" and sensex.instrument_token == "1"
    assert (
        db.scalar(
            select(func.count()).where(Instrument.segment == "IDX", Instrument.exchange == "NSE")
        )
        == 7
    )


def test_an_index_that_leaves_a_complete_list_becomes_inactive(db: Session):
    load(db, "nse_list", "nse_list_sample.csv")
    shorter = "\n".join(
        line for line in text("nse_list_sample.csv").splitlines() if "Nifty IT" not in line
    )
    log = import_file(
        db,
        KIND_BY_NAME["nse_list"],
        (shorter + "\n").encode(),
        trigger="daily",
        now=NOW,
        snapshot_date=date(2026, 12, 5),
    )
    assert log.counts_json["indices_deactivated"] == 1
    it = db.scalar(select(Instrument).where(Instrument.symbol == "NIFTY IT"))
    assert it is not None and it.active is False


def test_spot_instruments_are_linked_after_both_files_are_in(db: Session):
    load_all(db)
    nifty = get_underlying(db, "NIFTY")
    spot = db.get(Instrument, nifty.spot_instrument_id)
    assert spot.instrument_token == "26000"
    assert nifty.display_name == "Nifty 50" and "NIFTY 50" in nifty.aliases
    # The one index the file does not tie to its derivative name: named override, reported.
    midcp = get_underlying(db, "MIDCPNIFTY")
    assert db.get(Instrument, midcp.spot_instrument_id).symbol == "NIFTY MID SELECT"
    # A stock's spot is its NSE equity row, created from the list's EQ row.
    reliance = get_underlying(db, "RELIANCE")
    assert db.get(Instrument, reliance.spot_instrument_id).instrument_token == "2885"
    # No spot in the files: left unlinked, not guessed.
    assert get_underlying(db, "HDFCBANK").spot_instrument_id is None
    sensex = get_underlying(db, "SENSEX")
    assert db.get(Instrument, sensex.spot_instrument_id).exchange == "BSE"


def test_the_live_index_takes_its_token_from_the_spot_instrument(db: Session):
    with pytest.raises(ValidationError):  # nothing imported: no token to use, nothing guessed
        live_index_instrument(db, "NIFTY")
    load_all(db)
    live = live_index_instrument(db, "NIFTY")
    assert live.instrument_token == "26000" and live.symbol == "NIFTY-LIVE"
    assert live_index_instrument(db, "NIFTY").id == live.id
    with pytest.raises(ValidationError):
        live_index_instrument(db, "HDFCBANK")  # no spot token in the files


def test_bse_contracts_are_sent_to_the_bfo_venue(db: Session):
    load(db, "bfo_index", "bfo_index_sample.csv")
    load(db, "nfo_index", "nfo_index_sample.csv")
    bse = db.scalar(select(Instrument).where(Instrument.symbol == "SENSEX-FUT-2026-12-29"))
    nse = db.scalar(select(Instrument).where(Instrument.symbol == "NIFTY-FUT-2026-12-29"))
    assert (nse_venue(bse), nse_venue(nse)) == ("BFO", "NFO")


# ------------------------------------------------------------------ the import job


def test_a_failed_download_leaves_the_stored_data_untouched_and_shows_why(
    db: Session, session_factory
):
    load(db, "nfo_index", "nfo_index_sample.csv")
    before = db.scalar(select(func.count()).select_from(Instrument))

    def broken(url: str) -> bytes:
        raise master_files.DownloadFailed("the download answered HTTP 503")

    results = refresh_all(session_factory, trigger="daily", fetch=broken, now=NOW)
    assert {r["status"] for r in results} == {"failed"}
    assert all("HTTP 503" in r["reason"] for r in results)
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Instrument)) == before
    assert get_underlying(db, "NIFTY").active is True
    failed = db.scalars(select(FnoMasterImport).where(FnoMasterImport.status == "failed")).all()
    assert len(failed) == 5


def test_a_file_in_another_layout_is_refused_whole_with_the_columns_named(db: Session):
    load(db, "nfo_index", "nfo_index_sample.csv")
    old = "exchange_token,tradingsymbol,name,expiry,strike,tick_size,lot_size,instrument_type\n"
    log = import_file(
        db,
        KIND_BY_NAME["nfo_index"],
        (old + "1,A,A,,,,1,FUT\n").encode(),
        trigger="daily",
        now=NOW,
        snapshot_date=date(2026, 12, 5),
    )
    assert log.status == "failed"
    assert "missing columns" in log.reason and "Token" in log.reason
    assert get_underlying(db, "NIFTY").last_seen == DAY  # untouched


def test_a_file_far_smaller_than_the_last_good_one_is_not_trusted(db: Session):
    load(db, "nfo_index", "nfo_index_sample.csv")
    tiny = HEADER + "NFO,35001,65,NIFTY,NIFTY26DECFUT,FUTIDX,29-DEC-2026,-0.01,XX\n"
    log = import_file(
        db,
        KIND_BY_NAME["nfo_index"],
        tiny.encode(),
        trigger="daily",
        now=NOW,
        snapshot_date=date(2026, 12, 5),
    )
    assert log.status == "failed" and "under half" in log.reason
    assert get_underlying(db, "BANKNIFTY").active is True


def test_an_empty_or_wrong_kind_file_is_refused(db: Session):
    log = import_file(
        db, KIND_BY_NAME["nfo_index"], HEADER.encode(), trigger="manual", now=NOW, snapshot_date=DAY
    )
    assert log.status == "failed"
    wrong = import_file(
        db,
        KIND_BY_NAME["nfo_index"],
        text("nfo_stock_sample.csv").encode(),
        trigger="manual",
        now=NOW,
        snapshot_date=DAY,
    )
    assert wrong.status == "failed" and "nfo_stock" in wrong.reason
    assert issubclass(FileRefused, Exception)


def test_the_same_file_twice_is_unchanged_and_keeps_its_digest(db: Session):
    first = load(db, "nfo_index", "nfo_index_sample.csv")
    second = load(db, "nfo_index", "nfo_index_sample.csv")
    assert (first.status, second.status) == ("ok", "unchanged")
    assert first.sha256 == second.sha256 and len(first.sha256) == 64
    assert first.counts_json["digest"] == second.counts_json["digest"]


def test_refresh_all_imports_every_file_from_downloaded_bytes(db: Session, session_factory):
    by_url = {
        "nfo_index": "nfo_index_sample.csv",
        "nfo_stock": "nfo_stock_sample.csv",
        "bfo_index": "bfo_index_sample.csv",
        "nse_list": "nse_list_sample.csv",
        "bse_list": "bse_list_sample.csv",
    }
    urls = {}
    from app.core.config import get_settings

    for spec in master_files.FILE_KINDS:
        urls[str(getattr(get_settings(), spec.setting))] = by_url[spec.kind]

    def fetch(url: str) -> bytes:
        return (FIXTURES / urls[url]).read_bytes()

    results = refresh_all(session_factory, trigger="manual", fetch=fetch, now=NOW)
    assert [r["status"] for r in results] == ["ok"] * 5
    status = master_files.status(db)
    assert status["indices"] == {"NSE": 7, "BSE": 2}
    assert status["indices_not_tradable"] == 2
    assert status["underlyings"]["index:NFO"]["active"] >= 3
    assert all(f["last_good"] is not None for f in status["files"])


def test_a_file_with_no_link_is_skipped(db: Session, session_factory, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "fno_master_url_bse_list", "")
    results = refresh_all(
        session_factory, trigger="manual", fetch=lambda u: b"", now=NOW, kinds=("bse_list",)
    )
    assert results[0]["status"] == "off"


def test_the_daily_job_is_due_after_its_time_until_every_file_has_a_good_import(db: Session):
    at = master_files._refresh_time(master_files.get_settings())
    before = datetime(2026, 12, 4, 2, 0, tzinfo=UTC)  # 07:30 IST, before 08:30
    after = datetime(2026, 12, 4, 3, 30, tzinfo=UTC)  # 09:00 IST
    assert master_files._due(db, before, at) is False
    assert master_files._due(db, after, at) is True
    for kind, name in (
        ("nfo_index", "nfo_index_sample.csv"),
        ("nfo_stock", "nfo_stock_sample.csv"),
        ("bfo_index", "bfo_index_sample.csv"),
        ("nse_list", "nse_list_sample.csv"),
        ("bse_list", "bse_list_sample.csv"),
    ):
        load(db, kind, name)
    assert master_files._due(db, after, at) is False


def test_a_download_that_is_not_https_is_refused():
    with pytest.raises(master_files.DownloadFailed):
        real_download("http://example.com/x.csv")


def test_a_zip_with_one_file_is_opened_and_one_with_two_is_refused():
    import io
    import zipfile

    def make(names: list[str]) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n in names:
                z.writestr(n, "a,b\n1,2\n")
        return buf.getvalue()

    assert master_files._unzip(make(["a.csv"]), 1000).startswith(b"a,b")
    with pytest.raises(master_files.DownloadFailed):
        master_files._unzip(make(["a.csv", "b.csv"]), 1000)
    with pytest.raises(master_files.DownloadFailed):
        master_files._unzip(make(["a.csv"]), 3)


# ------------------------------------------------------------------ margin default


def test_an_underlying_with_no_margin_entry_falls_back_to_the_documented_default():
    assert margin_pct("SOMENEWSTOCK") == margin_pct("DEFAULT")
    model = margin_model_from_config()
    assert model.pct_by_underlying.get("SOMENEWSTOCK") is None
    assert model.required(Decimal("100000"), "SOMENEWSTOCK") == model.required(
        Decimal("100000"), ""
    )


# ------------------------------------------------------------------ routes


def test_the_underlyings_list_pages_and_filters(client: TestClient, auth_headers, db: Session):
    load_all(db)
    r = client.get("/api/v1/fno/underlyings?limit=3&offset=0", headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == db.scalar(select(func.count()).select_from(FnoUnderlying))
    assert len(body["items"]) == 3 and body["limit"] == 3
    keys = [i["key"] for i in body["items"]]
    assert keys == sorted(keys)
    second = client.get("/api/v1/fno/underlyings?limit=3&offset=3", headers=auth_headers).json()
    assert not set(keys) & {i["key"] for i in second["items"]}

    stocks = client.get(
        "/api/v1/fno/underlyings?kind=stock&exchange=NSE", headers=auth_headers
    ).json()
    assert {i["kind"] for i in stocks["items"]} == {"stock"}
    assert {"M&M", "BAJAJ-AUTO", "HDFCBANK"} <= {i["key"] for i in stocks["items"]}
    bse = client.get("/api/v1/fno/underlyings?exchange=BSE", headers=auth_headers).json()
    assert {i["key"] for i in bse["items"]} == {"SENSEX", "BANKEX"}
    found = client.get("/api/v1/fno/underlyings?search=nifty%20bank", headers=auth_headers).json()
    assert [i["key"] for i in found["items"]] == ["BANKNIFTY"]
    assert found["items"][0]["lot_size"] == 30 and found["items"][0]["strike_step"] == "100.000000"


def test_the_list_can_show_inactive_names_and_rejects_bad_filters(
    client: TestClient, auth_headers, db: Session
):
    load(db, "nfo_index", "nfo_index_sample.csv")
    db.execute(
        FnoUnderlying.__table__.update()
        .where(FnoUnderlying.key == "MIDCPNIFTY")
        .values(active=False)
    )
    db.commit()
    off = client.get("/api/v1/fno/underlyings?active=false", headers=auth_headers).json()
    assert [i["key"] for i in off["items"]] == ["MIDCPNIFTY"]
    assert client.get("/api/v1/fno/underlyings?kind=bond", headers=auth_headers).status_code == 422
    assert (
        client.get("/api/v1/fno/underlyings?limit=100000", headers=auth_headers).status_code == 422
    )
    assert client.get("/api/v1/fno/underlyings").status_code == 401


def test_the_underlying_detail_has_lot_expiries_step_and_spot(
    client: TestClient, auth_headers, db: Session, monkeypatch: pytest.MonkeyPatch
):
    # The detail lists only expiries from today on, so pin the route's clock to the files' day.
    monkeypatch.setattr(fno_api, "now_utc", lambda: NOW)
    load_all(db)
    r = client.get("/api/v1/fno/underlyings/NIFTY", headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["lot_size_today"] == 65 and body["strike_step"] == "50.000000"
    assert body["expiries"]["options"] == ["2026-12-08", "2026-12-29"]
    assert body["expiries"]["futures"] == ["2026-12-29", "2027-01-25"]
    assert body["lot_sizes"][0] == {"expiry": "2026-12-29", "lot_size": 65}
    assert body["spot_instrument"]["instrument_token"] == "26000"
    assert body["spot_instrument"]["tradable"] is True
    # A day later than an expiry, that expiry is no longer listed.
    monkeypatch.setattr(fno_api, "now_utc", lambda: datetime(2026, 12, 9, 4, 0, tzinfo=UTC))
    later = client.get("/api/v1/fno/underlyings/NIFTY", headers=auth_headers).json()
    assert later["expiries"]["options"] == ["2026-12-29"]
    hdfc = client.get("/api/v1/fno/underlyings/hdfcbank", headers=auth_headers).json()
    assert [x["lot_size"] for x in hdfc["lot_sizes"]] == [750, 650] and hdfc[
        "spot_instrument"
    ] is None
    assert client.get("/api/v1/fno/underlyings/NOPE", headers=auth_headers).status_code == 404


def test_past_expiries_are_not_listed(client: TestClient, auth_headers, db: Session):
    load(db, "nfo_index", "nfo_index_sample.csv")
    db.execute(
        FnoUnderlying.__table__.update()
        .where(FnoUnderlying.key == "NIFTY")
        .values(expiries={"FUT": ["2020-01-01", "2026-12-29"], "OPT": ["2020-01-01"]})
    )
    db.commit()
    body = client.get("/api/v1/fno/underlyings/NIFTY", headers=auth_headers).json()
    assert body["expiries"] == {"futures": ["2026-12-29"], "options": []}


def test_the_chain_expiry_and_contract_routes_accept_any_active_underlying(
    client: TestClient, auth_headers, db: Session
):
    load(db, "nfo_stock", "nfo_stock_sample.csv")
    load(db, "nfo_index", "nfo_index_sample.csv")
    r = client.get("/api/v1/fno/expiries?underlying=MIDCPNIFTY", headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["data_source"] == "scrip_master"
    assert [(e["expiry"], e["lot_size"]) for e in body["expiries"]] == [("2026-12-29", 120)]
    live = client.get("/api/v1/fno/live-expiries?underlying=MIDCPNIFTY", headers=auth_headers)
    assert live.status_code == 200 and live.json()["expiries"] == ["2026-12-29"]
    # With no live spot yet the live chain says so, rather than failing or guessing.
    chain = client.get(
        "/api/v1/fno/chain/live?underlying=MIDCPNIFTY&expiry=2026-12-29", headers=auth_headers
    )
    assert chain.status_code == 422
    assert "no live index data" in chain.json()["error"]["message"]
    # The synthetic as-of chain exists for the offline sample only.
    synth = client.get(
        "/api/v1/fno/chain?underlying=MIDCPNIFTY&expiry=2026-12-29&as_of=2026-12-01",
        headers=auth_headers,
    )
    assert synth.status_code == 422 and "no synthetic prices" in synth.json()["error"]["message"]


def test_unknown_and_inactive_underlyings_are_refused_by_the_existing_routes(
    client: TestClient, auth_headers, db: Session
):
    for path in ("expiries", "live-expiries", "continuous"):
        r = client.get(f"/api/v1/fno/{path}?underlying=NOPE", headers=auth_headers)
        assert r.status_code == 422 and r.json()["error"]["message"] == "unknown underlying", path
    load(db, "nfo_index", "nfo_index_sample.csv")
    db.execute(
        FnoUnderlying.__table__.update()
        .where(FnoUnderlying.key == "MIDCPNIFTY")
        .values(active=False)
    )
    db.commit()
    r = client.get("/api/v1/fno/expiries?underlying=MIDCPNIFTY", headers=auth_headers)
    assert r.status_code == 422


def test_the_sample_underlyings_still_work_offline(client: TestClient, auth_headers):
    r = client.get("/api/v1/fno/expiries?underlying=NIFTY", headers=auth_headers)
    assert r.status_code == 200 and r.json()["data_source"] != "scrip_master"
    assert r.json()["expiries"]


def test_the_master_status_and_the_owner_only_refresh(
    client: TestClient, auth_headers, db: Session, monkeypatch
):
    status = client.get("/api/v1/fno/master", headers=auth_headers)
    assert status.status_code == 200
    assert [f["kind"] for f in status.json()["files"]] == [
        "nfo_index",
        "nfo_stock",
        "bfo_index",
        "nse_list",
        "bse_list",
    ]
    assert all(f["latest"] is None for f in status.json()["files"])

    def failing(url: str, settings: object = None) -> bytes:
        raise master_files.DownloadFailed("the download answered HTTP 404")

    monkeypatch.setattr(master_files, "download", failing)
    refreshed = client.post("/api/v1/fno/master/refresh", headers=auth_headers)
    assert refreshed.status_code == 200, refreshed.text
    assert {r["status"] for r in refreshed.json()["results"]} == {"failed"}
    after = client.get("/api/v1/fno/master", headers=auth_headers).json()
    assert all("HTTP 404" in f["latest"]["reason"] for f in after["files"])
    assert all(f["last_good"] is None for f in after["files"])
    assert client.post("/api/v1/fno/master/refresh").status_code == 401


def test_a_member_who_is_not_the_owner_cannot_refresh(client: TestClient, db: Session):
    from app.core.security import create_access_token
    from app.db.models import User

    member = User(email="member@local", password_hash="x", role="member")
    db.add(member)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(member.id)}"}
    assert client.post("/api/v1/fno/master/refresh", headers=headers).status_code == 403
    assert client.get("/api/v1/fno/master", headers=headers).status_code == 200


def test_sync_and_link_are_safe_to_run_on_an_empty_database(db: Session):
    assert link_spots(db) == 0
    assert sync_underlyings(db, parse_scrip_master(HEADER, "empty"), DAY).created == 0
    assert import_scrip_master(db, parse_scrip_master(HEADER, "empty"), DAY).contracts_created == 0
    assert import_index_list(db, parse_index_list(HEADER, "empty", "NSE")).created == 0


def test_the_instruments_api_lists_every_index_with_token_and_tradable_flag(
    client: TestClient, auth_headers, db: Session
):
    load(db, "nse_list", "nse_list_sample.csv")
    load(db, "bse_list", "bse_list_sample.csv")
    r = client.get("/api/v1/instruments?segment=IDX&limit=500", headers=auth_headers)
    assert r.status_code == 200, r.text
    by_symbol = {i["symbol"]: i for i in r.json()}
    assert len(by_symbol) == 9  # seven NSE and two BSE indices
    assert by_symbol["INDIAVIX"]["tradable"] is False
    assert by_symbol["INDIAVIX"]["instrument_token"] == "26017"
    assert by_symbol["NIFTY"]["tradable"] is True
    # The search also finds an index by its display name, not only its short symbol.
    named = client.get("/api/v1/instruments?segment=IDX&q=india%20vix", headers=auth_headers).json()
    assert [i["symbol"] for i in named] == ["INDIAVIX"]


def test_a_paper_deployment_on_an_index_that_is_not_tradable_is_refused(
    client: TestClient, auth_headers, db: Session
):
    from tests.test_paper_api import FROM, PAPER, _account, _dsl, _version

    load(db, "nse_list", "nse_list_sample.csv")
    vix = db.scalar(select(Instrument).where(Instrument.symbol == "INDIAVIX"))
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    r = client.post(
        f"{PAPER}/deployments",
        json={
            "account_id": account_id,
            "strategy_version_id": version_id,
            "instrument_id": vix.id,
            "from_ts": FROM,
            "slippage_bps": "5",
        },
        headers=auth_headers,
    )
    assert r.status_code == 422 and "not tradable" in r.json()["error"]["message"]
