"""Tests for SBI TTBR lookup engine."""

import datetime as dt
from decimal import Decimal

from ibkr_tax_report.fx import SbiTtbrLookup


def test_sbi_ttbr_exact_and_prev_month_end(tmp_path):
    csv_file = tmp_path / "sbi.csv"
    csv_file.write_text(
        "DATE,TT BUY\n"
        "2026-01-30,85.50\n"
        "2026-02-02,85.75\n"
        "2026-02-27,86.10\n",
        encoding="utf-8",
    )
    fx = SbiTtbrLookup(str(csv_file))

    d, r = fx.get_exact_or_prev(dt.date(2026, 2, 2))
    assert d == dt.date(2026, 2, 2)
    assert r == Decimal("85.75")

    # Weekend falls back to preceding business day
    d, r = fx.get_exact_or_prev(dt.date(2026, 2, 1))
    assert d == dt.date(2026, 1, 30)
    assert r == Decimal("85.50")

    # Rule 115/128: any date in Feb uses last day of Jan (Jan 30)
    d, r = fx.get_prev_month_end(dt.date(2026, 2, 15))
    assert d == dt.date(2026, 1, 30)
    assert r == Decimal("85.50")
