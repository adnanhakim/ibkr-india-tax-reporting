"""SBI Telegraphic Transfer Buying Rate (TTBR) lookup engine."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Dict, List, Tuple

import pandas as pd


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
