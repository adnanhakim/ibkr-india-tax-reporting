"""Configuration dataclasses and loader for IBKR India Tax Reporter."""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

from .utils import parse_ibkr_date


@dataclass
class FilePathsConfig:
    """Input CSV paths and output Excel workbook path."""

    daily_valuations_csv: str = None
    historical_transactions_csv: str = None
    prior_year_activity_csv: Optional[str] = None
    sbi_tt_rates_csv: Optional[str] = None
    output_excel_xlsx: str = "IBKR_India_Tax_Report.xlsx"


@dataclass
class ApiConfig:
    """External API enrichment and caching settings."""

    enabled: bool = True
    cache_dir: str = ".cache/ibkr_tax_report"
    sec_edgar_user_agent: str = "IBKRTaxReporter/1.0 (ibkr-tax-reporter@example.com)"
    sbi_tt_rates_url: str = (
        "https://raw.githubusercontent.com/sahilgupta/sbi-fx-ratekeeper/main/csv_files/SBI_REFERENCE_RATES_USD.csv"
    )
    timeout_seconds: int = 15
    refresh_cache: bool = False


@dataclass
class TaxConfig:
    """Top-level configuration for tax calculation and reporting."""

    calendar_year: int = 2026
    financial_year_start: dt.date = field(default_factory=lambda: dt.date(2026, 4, 1))
    financial_year_end: dt.date = field(default_factory=lambda: dt.date(2027, 3, 31))
    account_open_date: str = ""
    taxpayer_tin_or_pan: str = "YOUR_PAN_HERE"
    effective_slab_tax_rate: float = 0.312
    ltcg_tax_rate: float = 0.13
    ltcg_holding_days: int = 730
    files: FilePathsConfig = field(default_factory=FilePathsConfig)
    api: ApiConfig = field(default_factory=ApiConfig)
    dtaa_overrides: Dict[str, Dict[str, str]] = field(default_factory=dict)
    entity_overrides: Dict[str, Dict[str, str]] = field(default_factory=dict)

    @property
    def cy_start(self) -> dt.date:
        return dt.date(self.calendar_year, 1, 1)

    @property
    def cy_end(self) -> dt.date:
        return dt.date(self.calendar_year, 12, 31)


def _merge_dataclass(dc_cls, data: Dict[str, Any]):
    valid_fields = {f.name for f in dc_cls.__dataclass_fields__.values()}
    filtered = {k: v for k, v in data.items() if k in valid_fields}
    return dc_cls(**filtered)


def load_config(config_path: Optional[str] = None) -> TaxConfig:
    """Load configuration from a JSON file if provided or if config.json exists in CWD."""
    raw: Dict[str, Any] = {}
    resolved_path: Optional[Path] = None

    if config_path:
        resolved_path = Path(config_path)
        if not resolved_path.exists():
            raise FileNotFoundError(f"Config file not found: {config_path}")
    elif Path("config.json").exists():
        resolved_path = Path("config.json")

    if resolved_path is not None:
        with resolved_path.open("r", encoding="utf-8") as f:
            raw = json.load(f)

    files_cfg = _merge_dataclass(FilePathsConfig, raw.get("files", {}))
    api_cfg = _merge_dataclass(ApiConfig, raw.get("api", {}))

    env_ua = os.environ.get("SEC_EDGAR_USER_AGENT")
    if env_ua:
        api_cfg.sec_edgar_user_agent = env_ua

    fy_start = parse_ibkr_date(raw.get("financial_year_start", "2026-04-01"))
    fy_end = parse_ibkr_date(raw.get("financial_year_end", "2027-03-31"))
    if fy_start is None or fy_end is None:
        raise ValueError("financial_year_start and financial_year_end must be valid dates")

    return TaxConfig(
        calendar_year=int(raw.get("calendar_year", 2026)),
        financial_year_start=fy_start,
        financial_year_end=fy_end,
        account_open_date=str(raw.get("account_open_date", "")),
        taxpayer_tin_or_pan=str(raw.get("taxpayer_tin_or_pan", "YOUR_PAN_HERE")),
        effective_slab_tax_rate=float(raw.get("effective_slab_tax_rate", 0.312)),
        ltcg_tax_rate=float(raw.get("ltcg_tax_rate", 0.13)),
        ltcg_holding_days=int(raw.get("ltcg_holding_days", 730)),
        files=files_cfg,
        api=api_cfg,
        dtaa_overrides=raw.get("dtaa_overrides", {}),
        entity_overrides=raw.get("entity_overrides", {}),
    )
