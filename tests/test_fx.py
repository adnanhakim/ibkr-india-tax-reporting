"""Tests for SBI TTBR lookup engine and auto-download resolver."""

import datetime as dt
import io
import os
from decimal import Decimal
from unittest.mock import patch

from ibkr_tax_report.config import ApiConfig
from ibkr_tax_report.fx import SbiTtbrLookup, resolve_sbi_tt_rates_csv


class _FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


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


def test_resolve_sbi_tt_rates_downloads_and_caches(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    api_cfg = ApiConfig(enabled=True, cache_dir=str(tmp_path / "cache"))
    csv_bytes = b"DATE,TT BUY\n2026-01-30,85.50\n"

    orig_cwd = os.getcwd()
    try:
        os.chdir(tmp_path)
        with patch("urllib.request.urlopen", return_value=_FakeResp(csv_bytes)):
            resolved = resolve_sbi_tt_rates_csv(None, api_cfg)

        assert resolved.endswith("SBI_REFERENCE_RATES_USD.csv")
        fx = SbiTtbrLookup(resolved)
        assert fx.get_exact_or_prev(dt.date(2026, 1, 30))[1] == Decimal("85.50")

        # Subsequent run with --no-api reads from cache without calling urlopen
        api_cfg_offline = ApiConfig(enabled=False, cache_dir=str(tmp_path / "cache"))
        with patch("urllib.request.urlopen", side_effect=AssertionError("Should use cache")):
            resolved2 = resolve_sbi_tt_rates_csv(None, api_cfg_offline)
        assert resolved2 == resolved
    finally:
        os.chdir(orig_cwd)
