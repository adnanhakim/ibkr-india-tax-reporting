"""Zerodha-specific configuration dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ZerodhaFilesConfig:
    """Input CSV paths and output Excel workbook path for Zerodha."""

    tax_pnl_csv: Optional[str] = None
    dividend_csv: Optional[str] = None
    output_excel_xlsx: str = "Zerodha_India_Tax_Report.xlsx"


@dataclass
class ZerodhaConfig:
    """Zerodha-specific file settings."""

    files: ZerodhaFilesConfig = field(default_factory=ZerodhaFilesConfig)
