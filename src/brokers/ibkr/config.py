"""IBKR-specific configuration dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class IbkrFilesConfig:
    """Input CSV paths and output Excel workbook path for IBKR."""

    daily_valuations_csv: Optional[str] = None
    historical_transactions_csv: Optional[str] = None
    prior_year_activity_csv: Optional[str] = None
    sbi_tt_rates_csv: Optional[str] = None
    output_excel_xlsx: str = "IBKR_India_Tax_Report.xlsx"


@dataclass
class IbkrConfig:
    """IBKR-specific account and file settings."""

    account_open_date: str = ""
    files: IbkrFilesConfig = field(default_factory=IbkrFilesConfig)
