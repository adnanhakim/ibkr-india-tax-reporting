"""Zerodha Schedule CG (111A / 112A), Dividends (Other Sources), and Table F (5-period) engines."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import Dict, List, Tuple

from ...config import TaxConfig
from ...utils import parse_ibkr_date, round2, round_int, to_dec
from .parsers import ZerodhaData

PERIOD_DEFS = [
    ("Period 1", "1 April to 15 June", "1st Advance Tax Instalment (15% cumulative)"),
    ("Period 2", "16 June to 15 September", "2nd Advance Tax Instalment (45% cumulative)"),
    ("Period 3", "16 September to 15 December", "3rd Advance Tax Instalment (75% cumulative)"),
    ("Period 4", "16 December to 15 March", "4th Advance Tax Instalment (100% cumulative)"),
    ("Period 5", "16 March to 31 March", "Year-end window (tax payable by 31 March)"),
]


def get_advance_tax_period(event_date: dt.date, fy_start_year: int) -> str:
    """Classify a date within an Indian FY into Period 1..5 for ITR Table F."""
    if event_date <= dt.date(fy_start_year, 6, 15):
        return "Period 1"
    if event_date <= dt.date(fy_start_year, 9, 15):
        return "Period 2"
    if event_date <= dt.date(fy_start_year, 12, 15):
        return "Period 3"
    if event_date <= dt.date(fy_start_year + 1, 3, 15):
        return "Period 4"
    return "Period 5"


def _deductible_charges(row: Dict[str, str]) -> Decimal:
    """Sum transfer charges excluding STT (STT is not deductible in Schedule CG)."""
    return (
        to_dec(row.get("Brokerage"))
        + to_dec(row.get("Exchange Transaction Charges"))
        + to_dec(row.get("IPFT"))
        + to_dec(row.get("SEBI Charges"))
        + to_dec(row.get("CGST"))
        + to_dec(row.get("SGST"))
        + to_dec(row.get("IGST"))
    )


def _build_cg_rows(
    trades: List[Dict[str, str]],
    section_label: str,
    fy_start: dt.date,
    fy_end: dt.date,
    fy_start_year: int,
) -> List[dict]:
    rows: List[dict] = []
    for r in trades:
        entry_d = parse_ibkr_date(r.get("Entry Date"))
        exit_d = parse_ibkr_date(r.get("Exit Date"))
        if not exit_d or not (fy_start <= exit_d <= fy_end):
            continue
        buy_val = to_dec(r.get("Buy Value"))
        sell_val = to_dec(r.get("Sell Value"))
        profit = to_dec(r.get("Taxable Profit") or r.get("Profit"))
        charges = _deductible_charges(r)
        stt = to_dec(r.get("STT"))
        period = get_advance_tax_period(exit_d, fy_start_year)

        rows.append(
            {
                "Section": section_label,
                "Symbol": r.get("Symbol", ""),
                "ISIN": r.get("ISIN", ""),
                "Entry_Date": entry_d.isoformat() if entry_d else "",
                "Exit_Date": exit_d.isoformat(),
                "Period": period,
                "Holding_Days": int(to_dec(r.get("Period of Holding"))),
                "Quantity": float(to_dec(r.get("Quantity"))),
                "Buy_Value_INR": round_int(buy_val),
                "Sell_Value_INR": round_int(sell_val),
                "Charges_Excl_STT_INR": round2(charges),
                "STT_INR": round2(stt),
                "Taxable_Profit_Loss_INR": round_int(profit),
                "Taxable_Profit_Exact_INR": round2(profit),
            }
        )
    return rows


def build_zerodha_schedules(
    data: ZerodhaData,
    config: TaxConfig,
) -> Tuple[List[dict], List[dict], List[dict], List[dict], List[dict], List[dict]]:
    """Compute Zerodha Schedule CG (111A/112A), Mutual Funds CG, Dividends, and Table F (5 periods)."""
    fy_start = config.financial_year_start
    fy_end = config.financial_year_end
    fy_start_year = fy_start.year

    stcg_111a = _build_cg_rows(data.stcg_trades, "Section 111A (STCG)", fy_start, fy_end, fy_start_year)
    ltcg_112a = _build_cg_rows(data.ltcg_trades, "Section 112A (LTCG)", fy_start, fy_end, fy_start_year)
    mf_cg = _build_cg_rows(data.mf_trades, "Mutual Funds", fy_start, fy_end, fy_start_year)

    div_rows: List[dict] = []
    for r in data.dividends:
        ex_d = parse_ibkr_date(r.get("Ex-Date") or r.get("Ex-date"))
        if not ex_d or not (fy_start <= ex_d <= fy_end):
            continue
        amt = to_dec(r.get("Net Dividend Amount"))
        period = get_advance_tax_period(ex_d, fy_start_year)
        div_rows.append(
            {
                "Sl. No.": len(div_rows) + 1,
                "Symbol": r.get("Symbol", "").rstrip("#"),
                "ISIN": r.get("ISIN", ""),
                "Ex_Date": ex_d.isoformat(),
                "Period": period,
                "Quantity": float(to_dec(r.get("Quantity"))),
                "Dividend_Per_Share_INR": round2(to_dec(r.get("Dividend Per Share"))),
                "Net_Dividend_INR": round_int(amt),
                "Net_Dividend_Exact_INR": round2(amt),
            }
        )

    # Table F: 5 Advance Tax Periods
    buckets = defaultdict(
        lambda: {"div": Decimal("0"), "stcg": Decimal("0"), "ltcg": Decimal("0"), "mf": Decimal("0")}
    )
    for r in div_rows:
        buckets[r["Period"]]["div"] += to_dec(r["Net_Dividend_Exact_INR"])
    for r in stcg_111a:
        buckets[r["Period"]]["stcg"] += to_dec(r["Taxable_Profit_Exact_INR"])
    for r in ltcg_112a:
        buckets[r["Period"]]["ltcg"] += to_dec(r["Taxable_Profit_Exact_INR"])
    for r in mf_cg:
        buckets[r["Period"]]["mf"] += to_dec(r["Taxable_Profit_Exact_INR"])

    table_f: List[dict] = []
    tot_div = tot_stcg = tot_ltcg = tot_mf = Decimal("0")
    for p_name, date_range, purpose in PERIOD_DEFS:
        b = buckets[p_name]
        tot_div += b["div"]
        tot_stcg += b["stcg"]
        tot_ltcg += b["ltcg"]
        tot_mf += b["mf"]
        table_f.append(
            {
                "Period": p_name,
                "Date Range": date_range,
                "Purpose / Advance Tax Window": purpose,
                "Dividends (Other Sources) INR": round_int(b["div"]),
                "STCG u/s 111A INR": round_int(b["stcg"]),
                "LTCG u/s 112A INR": round_int(b["ltcg"]),
                "Mutual Funds CG INR": round_int(b["mf"]),
                "Total Income INR": round_int(b["div"] + b["stcg"] + b["ltcg"] + b["mf"]),
            }
        )
    table_f.append(
        {
            "Period": "Total",
            "Date Range": f"{fy_start.isoformat()} to {fy_end.isoformat()}",
            "Purpose / Advance Tax Window": "Full Financial Year",
            "Dividends (Other Sources) INR": round_int(tot_div),
            "STCG u/s 111A INR": round_int(tot_stcg),
            "LTCG u/s 112A INR": round_int(tot_ltcg),
            "Mutual Funds CG INR": round_int(tot_mf),
            "Total Income INR": round_int(tot_div + tot_stcg + tot_ltcg + tot_mf),
        }
    )

    # Summary for Schedule CG 111A & 112A
    cg_summary = []
    for label, rows in [
        ("Section 111A (STCG)", stcg_111a),
        ("Section 112A (LTCG)", ltcg_112a),
        ("Mutual Funds", mf_cg),
    ]:
        buy_sum = sum((to_dec(r["Buy_Value_INR"]) for r in rows), Decimal("0"))
        sell_sum = sum((to_dec(r["Sell_Value_INR"]) for r in rows), Decimal("0"))
        chg_sum = sum((to_dec(r["Charges_Excl_STT_INR"]) for r in rows), Decimal("0"))
        pnl_sum = sum((to_dec(r["Taxable_Profit_Exact_INR"]) for r in rows), Decimal("0"))
        cg_summary.append(
            {
                "Section": label,
                "Trades_Count": len(rows),
                "Total_Buy_Value_INR": round_int(buy_sum),
                "Total_Sell_Value_INR": round_int(sell_sum),
                "Total_Charges_Excl_STT_INR": round_int(chg_sum),
                "Net_Capital_Gain_Loss_INR": round_int(pnl_sum),
            }
        )

    return table_f, cg_summary, stcg_111a, ltcg_112a, mf_cg, div_rows
