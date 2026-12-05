"""Schedule CG (Capital Gains) calculation engine (Rule 115 / Rule 206)."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Dict, List

from ....config import TaxConfig
from ....fx import SbiTtbrLookup
from ....models import EntityMetadata
from ....utils import parse_ibkr_date, round2, round_int, to_dec
from ..models import FlexData


def enrich_closed_lots(flex_data: FlexData) -> List[dict]:
    """Match IBKR CLOSED_LOT records to parent SELL executions for proceeds & brokerage."""
    sell_execs_by_key = defaultdict(list)
    for r in flex_data.trade_execs:
        if r.get("Buy/Sell") == "SELL":
            sell_execs_by_key[(r["Symbol"], parse_ibkr_date(r["TradeDate"]))].append(r)

    closed_lots_by_key = defaultdict(list)
    for r in flex_data.closed_lots:
        closed_lots_by_key[(r["Symbol"], parse_ibkr_date(r["TradeDate"]))].append(r)

    enriched = []
    for key, cl_list in closed_lots_by_key.items():
        sym, sell_date = key
        execs = sell_execs_by_key.get(key, [])
        tot_exec_qty = sum(abs(to_dec(e["Quantity"])) for e in execs)
        tot_exec_proceeds = sum(to_dec(e["Proceeds"]) for e in execs)
        tot_exec_comm = sum(abs(to_dec(e["IBCommission"])) for e in execs)

        for cl in cl_list:
            qty = abs(to_dec(cl["Quantity"]))
            share_ratio = (qty / tot_exec_qty) if tot_exec_qty > 0 else Decimal("1")
            cost_basis_usd = abs(to_dec(cl["CostBasis"]))
            fifo_pnl_usd = to_dec(cl["FifoPnlRealized"])

            if tot_exec_qty > 0:
                proceeds_usd = tot_exec_proceeds * share_ratio
                comm_usd = tot_exec_comm * share_ratio
            else:
                proceeds_usd = cost_basis_usd + fifo_pnl_usd
                comm_usd = Decimal("0")

            acq_date = parse_ibkr_date(cl["OpenDateTime"])
            sell_price_usd = (proceeds_usd / qty) if qty > 0 else Decimal("0")
            enriched.append(
                {
                    "status": "CLOSED",
                    "symbol": sym,
                    "description": cl.get("Description", ""),
                    "isin": cl.get("ISIN", ""),
                    "raw_country": cl.get("IssuerCountryCode", "") or "",
                    "acq_date": acq_date,
                    "close_date": sell_date,
                    "qty": qty,
                    "cost_basis_usd": cost_basis_usd,
                    "proceeds_usd": proceeds_usd,
                    "comm_usd": comm_usd,
                    "sell_price_usd": sell_price_usd,
                    "closing_qty": Decimal("0"),
                    "closing_price_usd": Decimal("0"),
                    "closing_val_usd": Decimal("0"),
                    "ibkr_fifo_pnl_usd": fifo_pnl_usd,
                }
            )
    return enriched


def build_schedule_cg(
    enriched_closed_lots: List[dict],
    config: TaxConfig,
    fx: SbiTtbrLookup,
    entity_meta: Dict[str, EntityMetadata],
) -> List[dict]:
    """Compute Schedule CG rows for closed lots within the Indian Financial Year."""
    schedule_cg = []
    for cl in enriched_closed_lots:
        if not (cl["close_date"] and config.financial_year_start <= cl["close_date"] <= config.financial_year_end):
            continue

        sym = cl["symbol"]
        meta = entity_meta.get(sym)
        country = meta.country_code if meta and meta.country_code else cl["raw_country"]
        holding_days = (cl["close_date"] - cl["acq_date"]).days
        cg_type = "LTCG" if holding_days > config.ltcg_holding_days else "STCG"

        buy_fx_d, buy_ttbr = fx.get_prev_month_end(cl["acq_date"])
        sell_fx_d, sell_ttbr = fx.get_prev_month_end(cl["close_date"])

        proceeds_inr = cl["proceeds_usd"] * sell_ttbr
        comm_inr = cl["comm_usd"] * sell_ttbr
        cost_inr = cl["cost_basis_usd"] * buy_ttbr
        net_gain_inr = proceeds_inr - comm_inr - cost_inr

        schedule_cg.append(
            {
                "Symbol": sym,
                "Country": country,
                "ISIN": cl["isin"],
                "Buy_Date": cl["acq_date"].isoformat(),
                "Sell_Date": cl["close_date"].isoformat(),
                "Holding_Days": holding_days,
                "Gain_Type": cg_type,
                "Quantity": float(cl["qty"]),
                "Proceeds_USD": round2(cl["proceeds_usd"]),
                "Brokerage_USD": round2(cl["comm_usd"]),
                "Sell_Rule115_TTBR_Date": sell_fx_d.isoformat(),
                "Sell_Rule115_TTBR": float(sell_ttbr),
                "Proceeds_INR": round_int(proceeds_inr),
                "Brokerage_INR": round_int(comm_inr),
                "Cost_Basis_USD": round2(cl["cost_basis_usd"]),
                "Buy_Rule115_TTBR_Date": buy_fx_d.isoformat(),
                "Buy_Rule115_TTBR": float(buy_ttbr),
                "Cost_Basis_INR": round_int(cost_inr),
                "Capital_Gain_Loss_INR": round_int(net_gain_inr),
                "IBKR_Realized_PnL_USD": round2(cl["ibkr_fifo_pnl_usd"]),
            }
        )
    return schedule_cg
