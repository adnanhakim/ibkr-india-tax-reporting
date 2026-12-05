"""End-to-end Zerodha tax report generation pipeline."""

from __future__ import annotations

from typing import List, Tuple

from ...config import TaxConfig
from ...exporter import export_workbook
from ...utils import round_int, to_dec
from .calculators import build_zerodha_schedules
from .parsers import parse_zerodha_tax_pnl_csv


def run_zerodha_pipeline(config: TaxConfig) -> List[Tuple[str, List[dict]]]:
    """Run Zerodha Schedule CG (111A/112A), Dividends, and Table F (5-period) pipeline."""
    z_files = config.zerodha.files
    data = parse_zerodha_tax_pnl_csv(z_files.tax_pnl_csv, z_files.dividend_csv)
    table_f, cg_summary, stcg_111a, ltcg_112a, mf_cg, div_rows = build_zerodha_schedules(data, config)

    stcg_net = sum((to_dec(r["Taxable_Profit_Exact_INR"]) for r in stcg_111a), to_dec(0))
    ltcg_net = sum((to_dec(r["Taxable_Profit_Exact_INR"]) for r in ltcg_112a), to_dec(0))
    mf_net = sum((to_dec(r["Taxable_Profit_Exact_INR"]) for r in mf_cg), to_dec(0))
    div_net = sum((to_dec(r["Net_Dividend_Exact_INR"]) for r in div_rows), to_dec(0))

    summary_rows = [
        {"Metric": "Zerodha Client ID", "Value": data.client_id, "Notes": data.client_name},
        {"Metric": "PAN", "Value": data.pan or config.taxpayer_tin_or_pan, "Notes": ""},
        {
            "Metric": "Financial Year",
            "Value": f"{config.financial_year_start} to {config.financial_year_end}",
            "Notes": "Schedule CG (111A / 112A) & Income from Other Sources",
        },
        {
            "Metric": "Section 111A (STCG) Net Profit/Loss (INR)",
            "Value": round_int(stcg_net),
            "Notes": f"{len(stcg_111a)} trade(s)",
        },
        {
            "Metric": "Section 112A (LTCG) Net Profit/Loss (INR)",
            "Value": round_int(ltcg_net),
            "Notes": f"{len(ltcg_112a)} trade(s)",
        },
        {
            "Metric": "Mutual Funds CG Net Profit/Loss (INR)",
            "Value": round_int(mf_net),
            "Notes": f"{len(mf_cg)} trade(s)",
        },
        {
            "Metric": "Dividends (Income from Other Sources) (INR)",
            "Value": round_int(div_net),
            "Notes": f"{len(div_rows)} dividend payout(s)",
        },
    ]

    sheets = [
        ("Summary_Reconciliation", summary_rows),
        ("Table_F_5_Periods", table_f),
        ("CG_Summary_111A_112A", cg_summary),
        ("Schedule_CG_111A_STCG", stcg_111a),
        ("Schedule_CG_112A_LTCG", ltcg_112a),
        ("Mutual_Funds_CG", mf_cg),
        ("Dividends_Other_Sources", div_rows),
    ]
    export_workbook(sheets, z_files.output_excel_xlsx)
    return sheets
