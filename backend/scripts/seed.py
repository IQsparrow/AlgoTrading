"""Seed script (Decision D15): create a user, a paper account + risk profile, sample instruments.

Run: python -m scripts.seed
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.money import money
from app.core.production_guard import is_production
from app.core.security import hash_password
from app.core.time import now_utc
from app.db.base import Base, SessionLocal, get_engine
from app.db.models import Account, CashLedger, Instrument, User
from app.fno.catalog import upsert_synthetic_contracts
from app.fx.pairs import ensure_pairs
from app.paper.service import create_account as create_paper_account

SAMPLE_INSTRUMENTS = [
    ("NIFTY 50", "NSE", "IDX", "Nifty 50 Index"),
    ("BANKNIFTY", "NSE", "IDX", "Nifty Bank Index"),
    ("RELIANCE", "NSE", "EQ", "Reliance Industries"),
    ("INFY", "NSE", "EQ", "Infosys Ltd"),
    ("TCS", "NSE", "EQ", "Tata Consultancy Services"),
    ("HDFCBANK", "NSE", "EQ", "HDFC Bank"),
]


def _backfill_opening_ledger(db: Session) -> None:
    """Accounts seeded before the cash ledger existed have capital but no ADJUST row, so cash
    reads 0.

    Post the opening ADJUST for any account whose ledger is empty. Accounts with ledger rows are
    not touched.
    """
    for account in db.scalars(select(Account)).all():
        has_rows = db.scalar(
            select(CashLedger.seq).where(CashLedger.account_id == account.id).limit(1)
        )
        if has_rows is None:
            capital = money(account.capital_allocation)
            db.add(
                CashLedger(
                    account_id=account.id,
                    entry_type="ADJUST",
                    amount=capital,
                    balance_after=capital,
                    ref_order_id=None,
                    ts_utc=now_utc(),
                )
            )
            print(f"backfilled opening ledger for account={account.name}")


def main() -> None:
    if is_production(get_settings()):
        raise SystemExit("scripts.seed is development only; use scripts.create_owner in production")
    Base.metadata.create_all(get_engine())  # convenience for first run; Alembic is source of truth

    db = SessionLocal()
    try:
        if db.query(User).count() == 0:
            user = User(
                email="owner@local", password_hash=hash_password("changeme"), role="owner"
            )
            db.add(user)
            db.flush()

            account = create_paper_account(db, user, name="Paper 1", capital=Decimal("100000"))
            print(f"seeded user={user.email} account={account.name}")

        _backfill_opening_ledger(db)

        if db.query(Instrument).count() == 0:
            for symbol, exch, seg, name in SAMPLE_INSTRUMENTS:
                db.add(Instrument(symbol=symbol, exchange=exch, segment=seg, name=name))
            print(f"seeded {len(SAMPLE_INSTRUMENTS)} instruments")
            db.flush()

        print(f"created {ensure_pairs(db)} Forex pairs (GLOBAL-SIM)")
        touched = upsert_synthetic_contracts(db)
        print(f"upserted {touched} synthetic futures contracts")
        db.commit()
        print("seed complete")
    finally:
        db.close()


if __name__ == "__main__":
    main()
