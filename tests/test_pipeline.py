"""End-to-end pipeline test against sample IBKR CSVs in workspace."""

from pathlib import Path

from ibkr_tax_report.config import ApiConfig, FilePathsConfig, TaxConfig
from ibkr_tax_report.pipeline import generate_tax_report


def test_end_to_end_offline_pipeline(tmp_path):
    repo_root = Path(__file__).resolve().parent.parent
    out_xlsx = tmp_path / "report.xlsx"

    cfg = TaxConfig(
        files=FilePathsConfig(
            daily_valuations_csv=str(repo_root / "Schedule_FA_-_Daily_Valuations.csv"),
            historical_transactions_csv=str(repo_root / "Schedule_FA_-_Historical_Transaction (1).csv"),
            prior_year_activity_csv=str(repo_root / "U18396040_20251231.csv"),
            sbi_tt_rates_csv=str(repo_root / "SBI_REFERENCE_RATES_USD.csv"),
            output_excel_xlsx=str(out_xlsx),
        ),
        api=ApiConfig(enabled=False, cache_dir=str(tmp_path / "cache")),
    )

    sheets = dict(generate_tax_report(cfg))
    assert out_xlsx.exists()
    assert len(sheets) == 10

    a3_by_sym = {r["Symbol"]: r for r in sheets["FA_Table_A3_Equity"]}
    assert a3_by_sym["MELI"]["Country_Code"] == "UY"
    assert a3_by_sym["ASML"]["Country_Code"] == "NL"
    assert a3_by_sym["ADBE"]["Country_Code"] == "US"

    summary = {r["Metric"]: r for r in sheets["Summary_Reconciliation"]}
    assert summary["Cash Reconciliation Difference (USD)"]["Notes"] == "PASS (Exact Match)"


def test_optional_prior_year_activity_opened_this_year(tmp_path):
    repo_root = Path(__file__).resolve().parent.parent
    out_xlsx = tmp_path / "report_new_acct.xlsx"

    cfg = TaxConfig(
        calendar_year=2026,
        account_open_date="2026-02-01",
        files=FilePathsConfig(
            daily_valuations_csv=str(repo_root / "Schedule_FA_-_Daily_Valuations.csv"),
            historical_transactions_csv=str(repo_root / "Schedule_FA_-_Historical_Transaction (1).csv"),
            prior_year_activity_csv=None,
            sbi_tt_rates_csv=str(repo_root / "SBI_REFERENCE_RATES_USD.csv"),
            output_excel_xlsx=str(out_xlsx),
        ),
        api=ApiConfig(enabled=False, cache_dir=str(tmp_path / "cache")),
    )

    sheets = dict(generate_tax_report(cfg))
    summary = {r["Metric"]: r for r in sheets["Summary_Reconciliation"]}
    assert "Account opened in 2026" in summary["Cash Reconciliation - Starting Cash (USD)"]["Notes"]
    warning_vals = [r["Value"] for r in sheets["Summary_Reconciliation"] if r["Metric"].startswith("Action / Warning")]
    assert not any("prior_year_activity_csv was not provided" in str(w) for w in warning_vals)


def test_optional_prior_year_activity_existing_account_warns(tmp_path):
    repo_root = Path(__file__).resolve().parent.parent
    out_xlsx = tmp_path / "report_existing_acct.xlsx"

    cfg = TaxConfig(
        calendar_year=2026,
        account_open_date="2025-04-01",
        files=FilePathsConfig(
            daily_valuations_csv=str(repo_root / "Schedule_FA_-_Daily_Valuations.csv"),
            historical_transactions_csv=str(repo_root / "Schedule_FA_-_Historical_Transaction (1).csv"),
            prior_year_activity_csv=None,
            sbi_tt_rates_csv=str(repo_root / "SBI_REFERENCE_RATES_USD.csv"),
            output_excel_xlsx=str(out_xlsx),
        ),
        api=ApiConfig(enabled=False, cache_dir=str(tmp_path / "cache")),
    )

    sheets = dict(generate_tax_report(cfg))
    summary = {r["Metric"]: r for r in sheets["Summary_Reconciliation"]}
    assert "unverified" in summary["Cash Reconciliation - Starting Cash (USD)"]["Notes"]
    warning_vals = [r["Value"] for r in sheets["Summary_Reconciliation"] if r["Metric"].startswith("Action / Warning")]
    assert any("prior_year_activity_csv was not provided" in str(w) for w in warning_vals)
