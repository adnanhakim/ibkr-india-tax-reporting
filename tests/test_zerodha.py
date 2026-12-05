"""Tests for Zerodha Tax P&L, Dividends, Section 111A/112A, and Table F (5-period) calculations."""

import datetime as dt

from src.brokers.zerodha.calculators import get_advance_tax_period
from src.brokers.zerodha.config import ZerodhaConfig, ZerodhaFilesConfig
from src.brokers.zerodha.pipeline import run_zerodha_pipeline
from src.config import TaxConfig


def test_advance_tax_periods():
    assert get_advance_tax_period(dt.date(2025, 4, 1), 2025) == "Period 1"
    assert get_advance_tax_period(dt.date(2025, 6, 15), 2025) == "Period 1"
    assert get_advance_tax_period(dt.date(2025, 6, 16), 2025) == "Period 2"
    assert get_advance_tax_period(dt.date(2025, 9, 15), 2025) == "Period 2"
    assert get_advance_tax_period(dt.date(2025, 9, 16), 2025) == "Period 3"
    assert get_advance_tax_period(dt.date(2025, 12, 15), 2025) == "Period 3"
    assert get_advance_tax_period(dt.date(2025, 12, 16), 2025) == "Period 4"
    assert get_advance_tax_period(dt.date(2026, 3, 15), 2025) == "Period 4"
    assert get_advance_tax_period(dt.date(2026, 3, 16), 2025) == "Period 5"
    assert get_advance_tax_period(dt.date(2026, 3, 31), 2025) == "Period 5"


def test_zerodha_end_to_end_111a_112a_and_table_f(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    tax_csv = tmp_path / "zerodha_taxpnl.csv"
    tax_csv.write_text(
        ",Client ID,ZZ0001,\n"
        ",Client Name,TEST TAXPAYER,\n"
        ",PAN,AAAAA0000A,\n"
        ",Equity - Short Term,\n"
        ",Symbol,ISIN,Entry Date,Exit Date,Quantity,Buy Value,Sell Value,Profit,Period of Holding,Fair Market Value,Taxable Profit,Turnover,Brokerage,Exchange Transaction Charges,IPFT,SEBI Charges,CGST,SGST,IGST,Stamp Duty,STT\n"
        ",FOO,INE000000001,2025-07-01,2025-07-10,10,1000,1250,250,9,0,250,0,0,1.0,0.1,0.1,0,0,0.2,0,5\n"
        ",BAR,INE000000002,2025-08-01,2026-03-20,5,2000,2600,600,231,0,600,0,0,1.0,0.1,0.1,0,0,0.2,0,6\n"
        ",\n"
        ",Equity - Long Term,\n"
        ",Symbol,ISIN,Entry Date,Exit Date,Quantity,Buy Value,Sell Value,Profit,Period of Holding,Fair Market Value,Taxable Profit,Turnover,Brokerage,Exchange Transaction Charges,IPFT,SEBI Charges,CGST,SGST,IGST,Stamp Duty,STT\n"
        ",BAZ,INE000000003,2024-01-10,2025-10-05,20,4000,4800,800,634,0,800,0,0,1.5,0.1,0.1,0,0,0.3,0,10\n"
        ",\n"
        ",Mutual Funds,\n"
        ",Symbol,ISIN,Entry Date,Exit Date,Quantity,Buy Value,Sell Value,Profit,Period of Holding,Fair Market Value,Taxable Profit,Turnover,,,,,,,,,\n"
        ",MFUND,INF000000001,2024-01-01,2025-07-15,100,5000,5400,400,561,0,400,0,,,,,,,,,\n"
        ",\n",
        encoding="utf-8",
    )

    div_csv = tmp_path / "zerodha_div.csv"
    div_csv.write_text(
        ",Symbol,ISIN,Ex-Date,Quantity,Dividend Per Share,Net Dividend Amount\n"
        ",ALPHA,INE000000004,2025-05-10,10,5,50\n"
        ",BETA,INE000000005,2025-07-20,20,10,200\n"
        ",GAMMA,INE000000006,2026-01-15,15,4,60\n"
        ",Total Dividend Amount,,,,,310\n",
        encoding="utf-8",
    )

    out_xlsx = tmp_path / "zerodha_out.xlsx"
    cfg = TaxConfig(
        calendar_year=2025,
        zerodha=ZerodhaConfig(
            files=ZerodhaFilesConfig(
                tax_pnl_csv=str(tax_csv),
                dividend_csv=str(div_csv),
                output_excel_xlsx=str(out_xlsx),
            )
        ),
    )

    sheets = dict(run_zerodha_pipeline(cfg))
    assert out_xlsx.exists()

    tf = {r["Period"]: r for r in sheets["Table_F_5_Periods"]}
    assert tf["Period 1"]["Dividends (Other Sources) INR"] == 50
    assert tf["Period 2"]["Dividends (Other Sources) INR"] == 200
    assert tf["Period 2"]["STCG u/s 111A INR"] == 250
    assert tf["Period 2"]["Mutual Funds CG INR"] == 400
    assert tf["Period 3"]["LTCG u/s 112A INR"] == 800
    assert tf["Period 4"]["Dividends (Other Sources) INR"] == 60
    assert tf["Period 5"]["STCG u/s 111A INR"] == 600
    assert tf["Total"]["Dividends (Other Sources) INR"] == 310
    assert tf["Total"]["Mutual Funds CG INR"] == 400
