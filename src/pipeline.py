"""Top-level tax report generation dispatcher."""

from __future__ import annotations

from typing import List, Tuple

from .brokers.ibkr.pipeline import run_ibkr_pipeline
from .brokers.zerodha.pipeline import run_zerodha_pipeline
from .config import TaxConfig


def generate_tax_report(config: TaxConfig) -> List[Tuple[str, List[dict]]]:
    """Run tax report pipelines for all configured brokers."""
    all_sheets: List[Tuple[str, List[dict]]] = []
    ran = False

    if config.ibkr.files.daily_valuations_csv and config.ibkr.files.historical_transactions_csv:
        all_sheets.extend(run_ibkr_pipeline(config))
        ran = True

    if config.zerodha.files.tax_pnl_csv or config.zerodha.files.dividend_csv:
        all_sheets.extend(run_zerodha_pipeline(config))
        ran = True

    if not ran:
        raise ValueError(
            "No broker input files configured (set ibkr.files and/or zerodha.files in config.json)."
        )
    return all_sheets
