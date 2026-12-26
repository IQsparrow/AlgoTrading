"""Typed application settings (Decision D14). Single source for config/secrets."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Ragent"
    environment: str = "development"
    debug: bool = True

    # Core infra
    database_url: str = "postgresql+psycopg://algo:algo@db:5432/algo"
    redis_url: str = "redis://redis:6379/0"

    # Auth
    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 60
    # How long a browser stays signed in without use. The renewal lives in an httpOnly cookie that
    # only the auth routes receive; each use renews it, a password change ends it everywhere.
    session_ttl_days: int = 7
    # Encrypts saved broker credentials (D91). Empty in development derives a key from JWT_SECRET.
    credentials_key: SecretStr = SecretStr("")

    # Market / session defaults
    market_timezone: str = "Asia/Kolkata"  # IST session context
    stale_data_seconds: int = 120

    # Data storage
    parquet_dir: str = "/data/parquet"
    csv_data_dir: str = "/data/csv"  # CSVAdapter source folder: {SYMBOL}_{timeframe}.csv
    fno_data_dir: str = "/data/fno"  # user-supplied bhavcopy/ and scrip-master files (D54, D62)

    # Flattrade live market data (1b-d, docs/20). Secrets come from .env only.
    flattrade_api_key: str = ""
    flattrade_api_secret: SecretStr = SecretStr("")
    flattrade_redirect_url: str = ""  # registered per API key and per environment (D81)
    flattrade_auth_url: str = "https://auth.flattrade.in/"
    flattrade_token_url: str = "https://authapi.flattrade.in/trade/apitoken"
    flattrade_rest_base: str = "https://piconnect.flattrade.in/PiConnectAPI/"
    flattrade_ws_url: str = "wss://piconnect.flattrade.in/PiConnectWSAPI/"
    flattrade_body_encoding: str = "form"  # form | json; settled by the real check (docs/20 s7)
    flattrade_expected_ip: str = ""  # named in the IP error message only
    frontend_url: str = "http://localhost:5173"  # where the login callback sends the browser
    flattrade_scrip_master_url_nfo: str = ""  # set after the checklist confirms the URL
    # The broker's public contract files (D119). Download links read from the Pi docs page
    # (pi.flattrade.in/docs, Scrip Master); no login is needed. An empty value turns that file off.
    fno_master_refresh_enabled: bool = True  # the daily job; "refresh now" works either way
    fno_master_refresh_at_ist: str = "08:30"
    fno_master_timeout_seconds: int = 60
    fno_master_max_bytes: int = 40_000_000
    fno_master_url_nfo_index: str = (
        "https://flattrade.s3.ap-south-1.amazonaws.com/scripmaster/Nfo_Index_Derivatives.csv"
    )
    fno_master_url_nfo_stock: str = (
        "https://flattrade.s3.ap-south-1.amazonaws.com/scripmaster/Nfo_Equity_Derivatives.csv"
    )
    fno_master_url_bfo_index: str = (
        "https://flattrade.s3.ap-south-1.amazonaws.com/scripmaster/Bfo_Index_Derivatives.csv"
    )
    fno_master_url_nse_list: str = (
        "https://flattrade.s3.ap-south-1.amazonaws.com/scripmaster/NSE_Equity.csv"
    )
    fno_master_url_bse_list: str = (
        "https://flattrade.s3.ap-south-1.amazonaws.com/scripmaster/BSE_Equity.csv"
    )
    # Feed and quote limits (D77)
    feed_stale_seconds: int = 10
    live_max_subscriptions: int = 100  # the feed's own cap is unknown (docs/20 s3 item 8)
    live_max_depth_subscriptions: int = 5  # C-4: order books streamed at once
    tick_max_recordings: int = 10  # C-5: instruments whose trades are recorded at once
    tick_keep_days: int = 30  # C-5: recorded trades older than this are deleted; 0 keeps them
    live_gap_force_exit_min: int = 5  # D89: held option with no usable quote for longer exits
    live_gap_force_exit_on: bool = True  # D89
    quote_max_age_option_seconds: int = 60
    quote_max_age_future_seconds: int = 15
    spread_max_pct: Decimal = Decimal("2")
    spread_min_ticks: int = 2
    entry_cutoff_ist: str = "15:00"  # D84
    # OrderFlow gold feed (docs/orderflow). Nothing connects until the owner presses Start.
    orderflow_enabled: bool = True
    # Recording of that feed (D144). It runs only while the owner has it switched on.
    orderflow_data_dir: str = "/data/orderflow"
    orderflow_raw_keep_days: int = 14  # raw events; 0 keeps them. A pinned recording is kept
    orderflow_heatmap_keep_days: int = 7  # the heatmap by the second; by the minute it stays longer
    orderflow_totals_keep_days: int = 365  # minutes of trades and of the heatmap
    orderflow_disk_warn_gb: float = 10
    orderflow_disk_stop_gb: float = 5  # with less free space the recording ends
    # Indian OrderFlow (docs/indian-orderflow). Nothing connects until the owner presses Start.
    indian_orderflow_enabled: bool = True
    indian_orderflow_max_instruments: int = 20  # contracts streamed at once
    indian_orderflow_stale_seconds: int = 5  # silence in market hours before a book is stale
    live_runner_enabled: bool = False  # D80
    live_feed_enabled: bool = False  # I-2: market data only; never starts the live runner
    login_reminder_enabled: bool = False
    login_reminder_at_ist: str = "08:45"
    public_app_url: str = ""
    mt5_orders_enabled: bool = False  # D115: the server switch for MT5 orders (demo accounts only)
    mt5_bots_enabled: bool = False  # D116: the server switch for MT5 bots; orders must be on too
    # D155: the server switch for outside signals (Telegram) on MT5 bots; orders and bots too
    mt5_signals_enabled: bool = False

    # Alerts (Q5). Every channel is optional and configured only here; secrets are never logged.
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_chat_id: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""
    smtp_to: str = ""  # one address, or several separated by commas
    smtp_starttls: bool = True  # port 465 uses implicit TLS instead
    alert_throttle_seconds: int = 300  # one alert per event type and subject in this window
    alert_daily_summary: bool = False  # send the daily paper-live summary after 15:30 IST

    # Telegram signal reader (D107, docs/27). Off by default. Each user's bot token is saved in
    # the app, encrypted; it is not the alerts bot token above.
    telegram_reader_enabled: bool = False
    telegram_poll_seconds: int = 5
    telegram_max_message_age_seconds: int = 120  # an older message is logged and dropped
    # The user-account reader (D110): a second switch, off by default. It stores a session for a
    # whole Telegram account, so it is offered only when the owner turns it on as well.
    telegram_user_reader_enabled: bool = False
    telegram_user_poll_seconds: int = 30  # least time between two reads; never below 30


@lru_cache
def get_settings() -> Settings:
    return Settings()
