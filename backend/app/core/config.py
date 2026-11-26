"""Typed application settings (Decision D14). Single source for config/secrets."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Algo Platform"
    environment: str = "development"
    debug: bool = True

    # Core infra
    database_url: str = "postgresql+psycopg://algo:algo@db:5432/algo"
    redis_url: str = "redis://redis:6379/0"

    # Auth
    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 60

    # Market / session defaults
    market_timezone: str = "Asia/Kolkata"  # IST session context
    stale_data_seconds: int = 120

    # Data storage
    parquet_dir: str = "/data/parquet"
    csv_data_dir: str = "/data/csv"  # CSVAdapter source folder: {SYMBOL}_{timeframe}.csv
    fno_data_dir: str = "/data/fno"  # user-supplied bhavcopy/ and scrip-master files (D54, D62)


@lru_cache
def get_settings() -> Settings:
    return Settings()
