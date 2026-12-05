"""Top-level tax report generation dispatcher."""

from __future__ import annotations

from typing import List, Tuple

from .brokers.ibkr.pipeline import run_ibkr_pipeline
from .config import TaxConfig


def generate_tax_report(config: TaxConfig) -> List[Tuple[str, List[dict]]]:
    """Run tax report pipelines for all configured brokers."""
    if config.ibkr.files.daily_valuations_csv and config.ibkr.files.historical_transactions_csv:
        return run_ibkr_pipeline(config)
    raise ValueError("No broker input files configured (e.g. set ibkr.files in config.json).")
