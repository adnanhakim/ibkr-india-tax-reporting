"""Schedule FA (Table A2 Custodial & Table A3 Equity) and Daily Cash Ledger engines."""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal
from typing import Dict, List, Optional, Set, Tuple

from ....config import TaxConfig
from ....enrichment.country import CountryResolver
from ....fx import SbiTtbrLookup
from ....models import EntityMetadata
from ....utils import parse_ibkr_date, round2, round_int, to_dec
from ..models import ActivityInfo, FlexData
from .sessions import split_lots_into_holding_sessions

_SPLIT_RE = re.compile(r"SPLIT\s+(\d+(?:\.\d+)?)\s+FOR\s+(\d+(?:\.\d+)?)", re.IGNORECASE)


def _extract_splits_by_symbol(corp_actions: List[dict]) -> Dict[str, List[Tuple[dt.date, Decimal]]]:
    """Extract (effective_date, split_ratio) pairs per symbol from IBKR corporate actions."""
    splits: Dict[str, List[Tuple[dt.date, Decimal]]] = defaultdict(list)
    for ca in corp_actions:
        ca_type = (ca.get("Type") or "").strip().upper()
        desc = (ca.get("ActionDescription") or "").strip()
        if ca_type not in ("FS", "RS") and "SPLIT" not in desc.upper():
            continue
        m = _SPLIT_RE.search(desc)
        if not m:
            continue
        new_sh, old_sh = Decimal(m.group(1)), Decimal(m.group(2))
        if old_sh <= 0 or new_sh <= 0:
            continue
        split_date = parse_ibkr_date(
            ca.get("Report Date") or ca.get("ReportDate") or ca.get("Date/Time")
        )
        sym = (ca.get("Symbol") or "").strip()
        if sym and split_date:
            splits[sym].append((split_date, new_sh / old_sh))
    return splits


def _adjusted_lot_qty_on_date(
    lot: dict,
    eval_date: dt.date,
    sym_splits: List[Tuple[dt.date, Decimal]],
) -> Decimal:
    """Convert a lot's quantity (measured as of qty_as_of) to actual shares held on eval_date."""
    q = lot["qty"]
    qty_as_of = lot.get("qty_as_of")
    if not qty_as_of or not sym_splits:
        return q
    for split_date, ratio in sym_splits:
        if eval_date < split_date <= qty_as_of:
            q = q / ratio
        elif qty_as_of < split_date <= eval_date:
            q = q * ratio
    return q


def _build_lots_by_symbol(
    flex_data: FlexData,
    enriched_closed_lots: List[dict],
    config: TaxConfig,
) -> Dict[str, List[dict]]:
    """Combine open lots and CY-closed lots into a symbol-indexed mapping."""
    data_to_date = flex_data.data_to_date
    lots_by_symbol: Dict[str, List[dict]] = defaultdict(list)
    for r in flex_data.open_lots_rows:
        qty = to_dec(r["Quantity"])
        lots_by_symbol[r["Symbol"]].append(
            {
                "status": "OPEN",
                "symbol": r["Symbol"],
                "description": r.get("Description", ""),
                "isin": r.get("ISIN", ""),
                "raw_country": r.get("IssuerCountryCode", "") or "",
                "acq_date": parse_ibkr_date(r["OpenDateTime"]),
                "close_date": None,
                "qty_as_of": data_to_date,
                "qty": qty,
                "cost_basis_usd": to_dec(r["CostBasisMoney"]),
                "proceeds_usd": Decimal("0"),
                "comm_usd": Decimal("0"),
                "sell_price_usd": Decimal("0"),
                "closing_qty": qty,
                "closing_price_usd": to_dec(r["MarkPrice"]),
                "closing_val_usd": to_dec(r["PositionValue"]),
                "ibkr_fifo_pnl_usd": Decimal("0"),
            }
        )

    for cl in enriched_closed_lots:
        if cl["close_date"] and config.cy_start <= cl["close_date"] <= config.cy_end:
            lots_by_symbol[cl["symbol"]].append({**cl, "qty_as_of": cl["close_date"]})

    return lots_by_symbol


def _get_price_on_or_prev(
    sym_prices: Dict[dt.date, Decimal],
    sorted_price_dates: List[dt.date],
    target_d: dt.date,
    fallback_lots: List[dict],
) -> Decimal:
    """Return mark price on target_d, latest preceding date, or lot fallback price."""
    if target_d in sym_prices:
        return sym_prices[target_d]
    prev_p = Decimal("0")
    for pd_d in sorted_price_dates:
        if pd_d <= target_d:
            prev_p = sym_prices[pd_d]
        else:
            break
    if prev_p > 0:
        return prev_p
    for l in fallback_lots:
        if l["closing_price_usd"] > 0:
            return l["closing_price_usd"]
        if l["sell_price_usd"] > 0:
            return l["sell_price_usd"]
    return Decimal("0")


def build_daily_cash_ledger(
    flex_data: FlexData,
    enriched_closed_lots: List[dict],
    config: TaxConfig,
    fx: SbiTtbrLookup,
) -> Tuple[List[dict], Optional[dict], dict, Decimal, Decimal]:
    """Reconstruct daily USD/INR cash balance and Total Account NAV (Cash + Equity) for Table A2."""
    cash_events_by_date: Dict[dt.date, Dict[str, Decimal]] = defaultdict(
        lambda: {
            "deposits": Decimal("0"),
            "trades": Decimal("0"),
            "divs_pil": Decimal("0"),
            "wht": Decimal("0"),
        }
    )

    for r in flex_data.trade_execs:
        d = parse_ibkr_date(r["TradeDate"])
        if d and config.cy_start <= d <= config.cy_end:
            cash_events_by_date[d]["trades"] += to_dec(r["NetCash"])

    for r in flex_data.cash_txs:
        d = parse_ibkr_date(r.get("ReportDate") or r.get("Date/Time"))
        if not d or not (config.cy_start <= d <= config.cy_end):
            continue
        amt = to_dec(r["Amount"])
        tx_type = r.get("Type", "")
        if tx_type == "Deposits/Withdrawals":
            cash_events_by_date[d]["deposits"] += amt
        elif tx_type in ("Dividends", "Payment In Lieu Of Dividends"):
            cash_events_by_date[d]["divs_pil"] += amt
        elif tx_type == "Withholding Tax":
            cash_events_by_date[d]["wht"] += amt
        else:
            cash_events_by_date[d]["divs_pil"] += amt

    lots_by_symbol = _build_lots_by_symbol(flex_data, enriched_closed_lots, config)
    splits_by_sym = _extract_splits_by_symbol(flex_data.corp_actions)
    sorted_price_dates_by_sym = {
        sym: sorted(flex_data.daily_prices.get(sym, {}).keys())
        for sym in lots_by_symbol
    }

    daily_cash_audit: List[dict] = []
    running_cash = flex_data.starting_cash
    peak_cash_inr = Decimal("-1")
    peak_cash_rec: Optional[dict] = None
    peak_nav_inr = Decimal("-1")
    peak_nav_rec: Optional[dict] = None

    cur_d = flex_data.data_from_date
    while cur_d <= flex_data.data_to_date:
        ev = cash_events_by_date.get(cur_d)
        dep = ev["deposits"] if ev else Decimal("0")
        trd = ev["trades"] if ev else Decimal("0")
        div = ev["divs_pil"] if ev else Decimal("0")
        wht = ev["wht"] if ev else Decimal("0")
        open_c = running_cash
        running_cash = open_c + dep + trd + div + wht

        equity_usd = Decimal("0")
        for sym, sym_lots in lots_by_symbol.items():
            sym_splits = splits_by_sym.get(sym, [])
            qty_d = sum(
                (
                    _adjusted_lot_qty_on_date(l, cur_d, sym_splits)
                    for l in sym_lots
                    if l["acq_date"] <= cur_d and (l["close_date"] is None or l["close_date"] >= cur_d)
                ),
                Decimal("0"),
            )
            if qty_d > 0:
                p_usd = _get_price_on_or_prev(
                    flex_data.daily_prices.get(sym, {}),
                    sorted_price_dates_by_sym[sym],
                    cur_d,
                    sym_lots,
                )
                equity_usd += qty_d * p_usd

        fx_date, ttbr = fx.get_exact_or_prev(cur_d)
        cash_inr = running_cash * ttbr
        equity_inr = equity_usd * ttbr
        total_nav_usd = running_cash + equity_usd
        total_nav_inr = total_nav_usd * ttbr

        rec = {
            "Date": cur_d.isoformat(),
            "Opening_Cash_USD": round2(open_c),
            "Deposits_Withdrawals_USD": round2(dep),
            "Trades_NetCash_USD": round2(trd),
            "Dividends_PIL_USD": round2(div),
            "Withholding_Tax_USD": round2(wht),
            "Closing_Cash_USD": float(running_cash),
            "Equity_Value_USD": round2(equity_usd),
            "Total_NAV_USD": round2(total_nav_usd),
            "SBI_TTBR_Date": fx_date.isoformat(),
            "SBI_TTBR": float(ttbr),
            "Closing_Cash_INR": round2(cash_inr),
            "Equity_Value_INR": round2(equity_inr),
            "Total_NAV_INR": round2(total_nav_inr),
            "Is_Peak_Cash_INR": "",
            "Is_Peak_NAV_INR": "",
        }
        if cash_inr > peak_cash_inr:
            peak_cash_inr = cash_inr
            peak_cash_rec = rec
        if total_nav_inr > peak_nav_inr:
            peak_nav_inr = total_nav_inr
            peak_nav_rec = rec
        daily_cash_audit.append(rec)
        cur_d += dt.timedelta(days=1)

    if peak_cash_rec:
        peak_cash_rec["Is_Peak_Cash_INR"] = "YES"
    if peak_nav_rec:
        peak_nav_rec["Is_Peak_NAV_INR"] = "YES"

    closing_rec = daily_cash_audit[-1]
    cash_reconcile_diff = flex_data.ending_cash_ibkr - running_cash
    return daily_cash_audit, peak_nav_rec, closing_rec, running_cash, cash_reconcile_diff


def build_fa_table_a3(
    flex_data: FlexData,
    enriched_closed_lots: List[dict],
    cy_gross_div_by_sym_date: List[dict],
    config: TaxConfig,
    fx: SbiTtbrLookup,
    entity_meta: Dict[str, EntityMetadata],
    country_resolver: CountryResolver,
) -> Tuple[List[dict], List[dict], Set[str], int]:
    """Build session-level Schedule FA Table A3 rows and daily peak calculation audit."""
    data_to_date = flex_data.data_to_date
    splits_by_sym = _extract_splits_by_symbol(flex_data.corp_actions)

    lots_by_symbol: Dict[str, List[dict]] = defaultdict(list)
    for r in flex_data.open_lots_rows:
        qty = to_dec(r["Quantity"])
        lots_by_symbol[r["Symbol"]].append(
            {
                "status": "OPEN",
                "symbol": r["Symbol"],
                "description": r.get("Description", ""),
                "isin": r.get("ISIN", ""),
                "raw_country": r.get("IssuerCountryCode", "") or "",
                "acq_date": parse_ibkr_date(r["OpenDateTime"]),
                "close_date": None,
                "qty_as_of": data_to_date,
                "qty": qty,
                "cost_basis_usd": to_dec(r["CostBasisMoney"]),
                "proceeds_usd": Decimal("0"),
                "comm_usd": Decimal("0"),
                "sell_price_usd": Decimal("0"),
                "closing_qty": qty,
                "closing_price_usd": to_dec(r["MarkPrice"]),
                "closing_val_usd": to_dec(r["PositionValue"]),
                "ibkr_fifo_pnl_usd": Decimal("0"),
            }
        )

    for cl in enriched_closed_lots:
        if cl["close_date"] and config.cy_start <= cl["close_date"] <= config.cy_end:
            lots_by_symbol[cl["symbol"]].append({**cl, "qty_as_of": cl["close_date"]})

    fa_table_a3, session_peak_audit = [], []
    missing_address_symbols: Set[str] = set()

    for sym in sorted(lots_by_symbol.keys()):
        sessions = split_lots_into_holding_sessions(lots_by_symbol[sym])
        meta = entity_meta.get(sym)
        country_code = (meta.country_code if meta else "") or lots_by_symbol[sym][0]["raw_country"]
        entity_name = (meta.name if meta else "") or lots_by_symbol[sym][0]["description"]
        addr = meta.address if meta else ""
        zip_code = meta.zip_code if meta else ""
        if not addr:
            missing_address_symbols.add(sym)

        c_info = country_resolver.resolve(country_code)

        for sess_num, sess_lots in enumerate(sessions, start=1):
            first_lot = sess_lots[0]
            sess_start = min(l["acq_date"] for l in sess_lots)
            is_open = any(l["status"] == "OPEN" for l in sess_lots)
            sess_end = None if is_open else max(l["close_date"] for l in sess_lots)
            sess_status = "OPEN" if is_open else "CLOSED"

            init_val_usd = sum(l["cost_basis_usd"] for l in sess_lots)
            init_val_inr = Decimal("0")
            for l in sess_lots:
                _, l_ttbr = fx.get_exact_or_prev(l["acq_date"])
                init_val_inr += l["cost_basis_usd"] * l_ttbr

            closing_qty = sum(l["closing_qty"] for l in sess_lots)
            closing_val_usd = sum(l["closing_val_usd"] for l in sess_lots)
            _, close_ttbr = fx.get_exact_or_prev(data_to_date)
            closing_val_inr = closing_val_usd * close_ttbr

            sale_proc_usd = Decimal("0")
            sale_proc_inr = Decimal("0")
            for l in sess_lots:
                if l["status"] == "CLOSED" and l["close_date"]:
                    _, s_ttbr = fx.get_exact_or_prev(l["close_date"])
                    sale_proc_usd += l["proceeds_usd"]
                    sale_proc_inr += l["proceeds_usd"] * s_ttbr

            sess_div_usd = Decimal("0")
            sess_div_inr = Decimal("0")
            for dv in cy_gross_div_by_sym_date:
                if dv["symbol"] != sym:
                    continue
                if sess_start <= dv["ex_date"] and (sess_end is None or dv["ex_date"] < sess_end):
                    sess_div_usd += dv["amount_usd"]
                    sess_div_inr += dv["amount_inr_fa"]

            win_start = max(config.cy_start, sess_start)
            win_end = min(data_to_date, sess_end) if sess_end else data_to_date

            cand_dates = set(
                d for d in flex_data.daily_prices.get(sym, {}).keys() if win_start <= d <= win_end
            )
            for l in sess_lots:
                if win_start <= l["acq_date"] <= win_end:
                    cand_dates.add(l["acq_date"])
                if l["close_date"] and win_start <= l["close_date"] <= win_end:
                    cand_dates.add(l["close_date"])
            if is_open and win_start <= data_to_date <= win_end:
                cand_dates.add(data_to_date)

            best_inr_cand, best_usd_cand = None, None
            sym_prices = flex_data.daily_prices.get(sym, {})
            sorted_price_dates = sorted(sym_prices.keys())

            def get_price_on_or_prev(target_d: dt.date) -> Decimal:
                if target_d in sym_prices:
                    return sym_prices[target_d]
                prev_p = Decimal("0")
                for pd_d in sorted_price_dates:
                    if pd_d <= target_d:
                        prev_p = sym_prices[pd_d]
                    else:
                        break
                if prev_p > 0:
                    return prev_p
                for l in sess_lots:
                    if l["closing_price_usd"] > 0:
                        return l["closing_price_usd"]
                    if l["sell_price_usd"] > 0:
                        return l["sell_price_usd"]
                return Decimal("0")

            sym_splits = splits_by_sym.get(sym, [])
            for d in sorted(cand_dates):
                qty_d = sum(
                    _adjusted_lot_qty_on_date(l, d, sym_splits)
                    for l in sess_lots
                    if l["acq_date"] <= d and (l["close_date"] is None or l["close_date"] >= d)
                )
                if qty_d <= 0:
                    continue
                p_usd = get_price_on_or_prev(d)
                val_usd = qty_d * p_usd

                if sess_end == d and sale_proc_usd > val_usd:
                    val_usd = sale_proc_usd
                    p_usd = (sale_proc_usd / qty_d) if qty_d > 0 else p_usd

                fx_d, ttbr = fx.get_exact_or_prev(d)
                val_inr = val_usd * ttbr
                cand = (val_inr, val_usd, d, qty_d, p_usd, fx_d, ttbr)
                if best_inr_cand is None or val_inr > best_inr_cand[0]:
                    best_inr_cand = cand
                if best_usd_cand is None or val_usd > best_usd_cand[1]:
                    best_usd_cand = cand

            peak_inr, peak_usd, peak_d, peak_qty, peak_p_usd, peak_fx_d, peak_ttbr = best_inr_cand

            country_label = f"{c_info.isd}-{c_info.name}" if c_info.isd else c_info.name
            fa_table_a3.append(
                {
                    "Sl. No.": len(fa_table_a3) + 1,
                    "Country Name and Code": country_label,
                    "Name of entity": f"{entity_name.upper()} ({sym})",
                    "Address of entity": addr,
                    "Zip code": zip_code,
                    "Nature of entity": "Company",
                    "Date of acquiring the interest": sess_start.strftime("%d/%m/%Y"),
                    "Initial value of the investment": round_int(init_val_inr),
                    "Peak value of investment during the period": round_int(peak_inr),
                    "Closing balance": round_int(closing_val_inr),
                    "Total gross amount paid/credited with respect to the holding during the period": round_int(
                        sess_div_inr
                    ),
                    "Total gross proceeds from sale or redemption of investment during the period": round_int(
                        sale_proc_inr
                    ),
                    "Symbol": sym,
                    "Session": sess_num,
                    "Status": sess_status,
                    "Lots_in_Session": len(sess_lots),
                    "ISIN": first_lot["isin"],
                    "Country_Code": country_code,
                    "Date_Sold_Out": sess_end.isoformat() if sess_end else "",
                    "Initial_Value_USD": round2(init_val_usd),
                    "Peak_Date": peak_d.isoformat(),
                    "Peak_Qty": float(peak_qty),
                    "Peak_Value_USD": round2(peak_usd),
                    "Peak_TTBR": float(peak_ttbr),
                    "Closing_Qty": float(closing_qty),
                    "Closing_Value_USD": round2(closing_val_usd),
                    "Closing_TTBR": float(close_ttbr) if is_open else 0.0,
                }
            )

            session_peak_audit.append(
                {
                    "Symbol": sym,
                    "Session": sess_num,
                    "Status": sess_status,
                    "Lots_Count": len(sess_lots),
                    "Session_Start": sess_start.isoformat(),
                    "Session_End": sess_end.isoformat() if sess_end else "OPEN",
                    "CY_Window_Start": win_start.isoformat(),
                    "CY_Window_End": win_end.isoformat(),
                    "Days_Evaluated": len(cand_dates),
                    "Max_USD_Date": best_usd_cand[2].isoformat(),
                    "Max_USD_Qty": float(best_usd_cand[3]),
                    "Max_USD_Price": float(best_usd_cand[4]),
                    "Max_USD_Value": round2(best_usd_cand[1]),
                    "Peak_INR_Date": peak_d.isoformat(),
                    "Peak_INR_Qty": float(peak_qty),
                    "Peak_INR_Price_USD": float(peak_p_usd),
                    "Peak_INR_TTBR_Date": peak_fx_d.isoformat(),
                    "Peak_INR_TTBR": float(peak_ttbr),
                    "Peak_INR_Value": round2(peak_inr),
                    "FX_Shifted_Peak_Date": "YES" if best_usd_cand[2] != peak_d else "NO",
                    "Session_Div_USD": round2(sess_div_usd),
                    "Session_Div_INR": round2(sess_div_inr),
                }
            )

    return fa_table_a3, session_peak_audit, missing_address_symbols, len(lots_by_symbol)


def build_fa_table_a2(
    activity_info: ActivityInfo,
    flex_data: FlexData,
    config: TaxConfig,
    peak_nav_rec: dict,
    closing_rec: dict,
    tot_cy_div_inr: Decimal,
    tot_cy_sale_inr: Decimal,
    country_resolver: CountryResolver,
) -> List[dict]:
    """Build Schedule FA Table A2 (Foreign Custodial Account) using Total Account NAV."""
    c_info = country_resolver.resolve(activity_info.broker_country_code)
    country_label = f"{c_info.isd}-{c_info.name}" if c_info.isd else c_info.name
    open_dt = parse_ibkr_date(config.ibkr.account_open_date)
    open_date_str = open_dt.strftime("%d/%m/%Y") if open_dt else config.ibkr.account_open_date

    div_int = round_int(tot_cy_div_inr)
    sale_int = round_int(tot_cy_sale_inr)
    if div_int > 0 and sale_int > 0:
        nature_of_amt = "Dividend / Sale Proceeds"
    elif div_int > 0:
        nature_of_amt = "Dividend"
    elif sale_int > 0:
        nature_of_amt = "Sale Proceeds"
    else:
        nature_of_amt = ""

    return [
        {
            "Sl. No.": 1,
            "Country Name and Code": country_label,
            "Name of financial institution": activity_info.broker_name,
            "Address of financial institution": activity_info.broker_address,
            "ZIP Code": activity_info.broker_zip,
            "Account Number": flex_data.account_id,
            "Status": "Owner",
            "Account opening date": open_date_str,
            "Peak Balance During the Period": round_int(to_dec(peak_nav_rec["Total_NAV_INR"])),
            "Closing balance": round_int(to_dec(closing_rec["Total_NAV_INR"])),
            "Nature of Amount": nature_of_amt,
            "Amount": round_int(tot_cy_div_inr + tot_cy_sale_inr),
            "Peak_Balance_Date": peak_nav_rec["Date"],
            "Peak_Balance_USD": round2(to_dec(peak_nav_rec["Total_NAV_USD"])),
            "Peak_Balance_TTBR": peak_nav_rec["SBI_TTBR"],
            "Closing_Balance_Date": closing_rec["Date"],
            "Closing_Balance_USD": round2(to_dec(closing_rec["Total_NAV_USD"])),
            "Closing_Balance_TTBR": closing_rec["SBI_TTBR"],
            "Gross_Dividend_INR": div_int,
            "Gross_Sale_Proceeds_INR": sale_int,
        }
    ]
