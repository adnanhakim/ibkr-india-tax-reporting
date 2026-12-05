"""Shared numeric and date parsing utilities."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional


def to_dec(val: Any) -> Decimal:
    """Convert a string or numeric value to Decimal, defaulting empty/None to 0."""
    if val is None or str(val).strip() == "":
        return Decimal("0")
    return Decimal(str(val).strip())


def round2(val: Decimal) -> float:
    """Round a Decimal to 2 decimal places using ROUND_HALF_UP and return float."""
    return float(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def round_int(val: Decimal) -> int:
    """Round a Decimal to nearest integer using ROUND_HALF_UP (49.49 -> 49, 49.5 -> 50)."""
    return int(val.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def parse_ibkr_date(val: Any) -> Optional[dt.date]:
    """Parse an IBKR date or datetime string (YYYY-MM-DD, YYYYMMDD, or DD-MM-YYYY)."""
    if not val or not str(val).strip():
        return None
    s = str(val).strip().split(";")[0].split(" ")[0]
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%d-%m-%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognised IBKR date format: {val}")
