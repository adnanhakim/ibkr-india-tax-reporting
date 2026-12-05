"""SBI Telegraphic Transfer Buying Rate (TTBR) lookup engine."""

from __future__ import annotations

import datetime as dt
import logging
import time
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

from .config import ApiConfig

logger = logging.getLogger(__name__)


def resolve_sbi_tt_rates_csv(
    configured_path: Optional[str],
    api_config: ApiConfig,
) -> str:
    """Return local SBI TT rates CSV path, or download & cache it from api_config.sbi_tt_rates_url."""
    if configured_path and Path(configured_path).exists():
        return configured_path

    default_local = Path("SBI_REFERENCE_RATES_USD.csv")
    if not configured_path and default_local.exists() and not api_config.refresh_cache:
        return str(default_local)

    cache_path = Path(api_config.cache_dir) / "SBI_REFERENCE_RATES_USD.csv"
    cache_fresh = (
        not api_config.refresh_cache
        and cache_path.exists()
        and (time.time() - cache_path.stat().st_mtime) <= 86400
    )
    if cache_fresh or (not api_config.enabled and cache_path.exists()):
        return str(cache_path)

    if api_config.enabled and api_config.sbi_tt_rates_url:
        req = urllib.request.Request(
            api_config.sbi_tt_rates_url,
            headers={"User-Agent": "IBKRTaxReporter/1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=api_config.timeout_seconds) as resp:
                content = resp.read()
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_bytes(content)
                logger.info("Downloaded SBI TT rates to %s", cache_path)
                return str(cache_path)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
            logger.warning("Failed to download SBI TT rates from %s: %s", api_config.sbi_tt_rates_url, exc)

    if cache_path.exists():
        return str(cache_path)
    if default_local.exists():
        return str(default_local)

    raise FileNotFoundError(
        "SBI TT rates CSV not found locally and could not be downloaded. "
        "Provide files.sbi_tt_rates_csv in config.json or run with network access."
    )


class SbiTtbrLookup:
    """Loads SBI reference rates CSV and provides exact & preceding-month-end lookups."""

    def __init__(self, csv_path: str):
        df = pd.read_csv(csv_path)
        df.columns = [c.strip().upper() for c in df.columns]

        date_col = next((c for c in df.columns if "DATE" in c), None)
        rate_col = next((c for c in df.columns if "TT BUY" in c or "TT_BUY" in c), None)
        if not date_col or not rate_col:
            raise ValueError(
                f"Could not locate DATE / TT BUY columns in {csv_path}. Found: {list(df.columns)}"
            )

        df["_dt"] = pd.to_datetime(df[date_col], errors="coerce").dt.date
        df["_rate"] = pd.to_numeric(df[rate_col], errors="coerce")
        df = df.dropna(subset=["_dt", "_rate"])
        df = df[df["_rate"] > 0].sort_values("_dt").drop_duplicates(subset=["_dt"], keep="last")

        self.dates: List[dt.date] = list(df["_dt"])
        self.rates: Dict[dt.date, Decimal] = {
            d: Decimal(str(r)) for d, r in zip(df["_dt"], df["_rate"])
        }
        if not self.dates:
            raise ValueError(f"No valid positive TT BUY rates found in {csv_path}")

    def get_exact_or_prev(self, target_date: dt.date) -> Tuple[dt.date, Decimal]:
        """Schedule FA lookup: exact date or latest preceding published business day."""
        if target_date in self.rates:
            return target_date, self.rates[target_date]
        lo, hi = 0, len(self.dates) - 1
        best = None
        while lo <= hi:
            mid = (lo + hi) // 2
            if self.dates[mid] <= target_date:
                best = self.dates[mid]
                lo = mid + 1
            else:
                hi = mid - 1
        if best is None:
            best = self.dates[0]
        return best, self.rates[best]

    def get_prev_month_end(self, event_date: dt.date) -> Tuple[dt.date, Decimal]:
        """Rule 115 / Rule 128 lookup: last day of the immediately preceding month."""
        first_of_month = event_date.replace(day=1)
        prev_month_end = first_of_month - dt.timedelta(days=1)
        return self.get_exact_or_prev(prev_month_end)
