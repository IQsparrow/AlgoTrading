"""Adapter registry: maps a source name to a configured adapter (swap providers here)."""
from __future__ import annotations

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.data.adapters.base import DataAdapter
from app.data.adapters.csv_adapter import CSVAdapter
from app.data.synthetic import SyntheticAdapter


def get_adapter(source: str) -> DataAdapter:
    if source == "csv":
        return CSVAdapter(get_settings().csv_data_dir)
    if source == "synthetic":
        return SyntheticAdapter()
    raise ValidationError(f"unknown data source: {source}")
