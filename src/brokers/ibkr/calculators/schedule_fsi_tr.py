"""Dividends/WHT audit, Schedule FSI, Schedule TR, and Form 67 / Form 44 engines."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Dict, List, Tuple

from ....config import TaxConfig
from ....enrichment.country import CountryResolver
from ....fx import SbiTtbrLookup
from ....models import EntityMetadata
from ....utils import parse_ibkr_date, round2, round_int, to_dec
from ..models import FlexData


def build_div_wht_audit(
    flex_data: FlexData,
    config: TaxConfig,
    fx: SbiTtbrLookup,
    entity_meta: Dict[str, EntityMetadata],
) -> Tuple[List[dict], List[dict]]:
    """Build Dividends & Withholding Tax audit rows and CY gross dividends for Table A3."""
    div_wht_audit: List[dict] = []
    cy_gross_div_by_sym_date: List[dict] = []

    for r in flex_data.cash_txs:
        tx_type = r.get("Type", "")
        if tx_type not in ("Dividends", "Payment In Lieu Of Dividends", "Withholding Tax"):
            continue

        rep_date = parse_ibkr_date(r.get("ReportDate") or r.get("Date/Time"))
        if rep_date is None:
            continue
        ex_date = parse_ibkr_date(r.get("ExDate"))
        sym = r.get("Symbol", "")
        raw_country = r.get("IssuerCountryCode", "") or ""
        meta = entity_meta.get(sym)
        country = meta.country_code if meta and meta.country_code else raw_country
        amt_usd = to_dec(r["Amount"])

        fa_fx_d, fa_ttbr = fx.get_exact_or_prev(rep_date)
        r115_fx_d, r115_ttbr = fx.get_prev_month_end(rep_date)

        in_cy = config.cy_start <= rep_date <= config.cy_end
        in_fy = config.financial_year_start <= rep_date <= config.financial_year_end

        div_wht_audit.append(
            {
                "Symbol": sym,
                "Country": country,
                "Type": tx_type,
                "ReportDate": rep_date.isoformat(),
                "ExDate": ex_date.isoformat() if ex_date else "",
                "In_CY_FA": "YES" if in_cy else "NO",
                "In_FY_FSI": "YES" if in_fy else "NO",
                "Amount_USD": float(amt_usd),
                "FA_TTBR_Date": fa_fx_d.isoformat(),
                "FA_TTBR": float(fa_ttbr),
                "FA_Amount_INR": round2(amt_usd * fa_ttbr),
                "Rule115_128_TTBR_Date": r115_fx_d.isoformat(),
                "Rule115_128_TTBR": float(r115_ttbr),
                "Rule115_128_Amount_INR": round2(amt_usd * r115_ttbr),
                "Description": r.get("Description", ""),
            }
        )

        if in_cy and tx_type in ("Dividends", "Payment In Lieu Of Dividends"):
            cy_gross_div_by_sym_date.append(
                {
                    "symbol": sym,
                    "ex_date": ex_date or rep_date,
                    "rep_date": rep_date,
                    "amount_usd": amt_usd,
                    "amount_inr_fa": amt_usd * fa_ttbr,
                }
            )

    return div_wht_audit, cy_gross_div_by_sym_date


def build_fsi_tr_form67(
    div_wht_audit: List[dict],
    schedule_cg: List[dict],
    config: TaxConfig,
    country_resolver: CountryResolver,
) -> Tuple[List[dict], List[dict], List[dict]]:
    """Build Schedule FSI, Schedule TR, and Form 67 / Form 44 rows for the Financial Year."""
    fsi_buckets = defaultdict(
        lambda: {"income_inr": Decimal("0"), "tax_paid_inr": Decimal("0"), "indian_tax_inr": Decimal("0"), "tax_rate": Decimal("0")}
    )

    div_rate = Decimal(str(config.effective_slab_tax_rate))
    for r in div_wht_audit:
        if r["In_FY_FSI"] != "YES":
            continue
        key = (r["Country"], "Income from Other Sources")
        fsi_buckets[key]["tax_rate"] = div_rate
        if r["Type"] in ("Dividends", "Payment In Lieu Of Dividends"):
            amt = to_dec(r["Rule115_128_Amount_INR"])
            fsi_buckets[key]["income_inr"] += amt
            fsi_buckets[key]["indian_tax_inr"] += amt * div_rate
        elif r["Type"] == "Withholding Tax":
            fsi_buckets[key]["tax_paid_inr"] += abs(to_dec(r["Rule115_128_Amount_INR"]))

    cg_by_country_type = defaultdict(Decimal)
    for r in schedule_cg:
        cg_by_country_type[(r["Country"], r["Gain_Type"])] += to_dec(r["Capital_Gain_Loss_INR"])

    for (c, gtype), net_val in cg_by_country_type.items():
        if net_val > 0:
            key = (c, "Capital Gains")
            rate = Decimal(
                str(config.ltcg_tax_rate if gtype == "LTCG" else config.effective_slab_tax_rate)
            )
            fsi_buckets[key]["income_inr"] += net_val
            fsi_buckets[key]["indian_tax_inr"] += net_val * rate
            fsi_buckets[key]["tax_rate"] = rate

    schedule_fsi, form_67_rows = [], []
    tr_by_country = defaultdict(lambda: {"tax_paid": Decimal("0"), "relief": Decimal("0")})

    for (c, head), vals in sorted(fsi_buckets.items()):
        c_info = country_resolver.resolve(c)
        inc = vals["income_inr"]
        tax_paid = vals["tax_paid_inr"]
        indian_tax = vals["indian_tax_inr"]
        relief = min(tax_paid, indian_tax)
        article = c_info.dtaa_div_article if "Other Sources" in head else c_info.dtaa_cg_article

        schedule_fsi.append(
            {
                "Sl. No.": len(schedule_fsi) + 1,
                "Country Code": c_info.isd,
                "Taxpayer Identification Number": config.taxpayer_tin_or_pan,
                "Head of Income": head,
                "Income from outside India (included in Part B-TI)": round_int(inc),
                "Tax paid outside India": round_int(tax_paid),
                "Tax payable on such income under normal provisions in India": round_int(indian_tax),
                "Tax relief available in India (e) = (c) or (d) whichever is lower": round_int(relief),
                "Relevant article of DTAA if relief claimed u/s 90 or 90A": article if relief > 0 else "",
                "Country_Name": c_info.name,
            }
        )

        if tax_paid > 0:
            form_67_rows.append(
                {
                    "Country_Name": c_info.name,
                    "Country_ISD": c_info.isd,
                    "Source_of_Income": head,
                    "Income_Outside_India_INR": round_int(inc),
                    "Foreign_Tax_Paid_Rule128_INR": round_int(tax_paid),
                    "Indian_Tax_Payable_INR": round_int(indian_tax),
                    "Relief_Claimed_Sec90_INR": round_int(relief),
                    "DTAA_Article": article,
                    "Tax_Rate_Applied_India": f"{float(vals['tax_rate']) * 100:.2f}%",
                }
            )
            tr_by_country[c]["tax_paid"] += tax_paid
            tr_by_country[c]["relief"] += relief

    schedule_tr = []
    for c, vals in sorted(tr_by_country.items()):
        c_info = country_resolver.resolve(c)
        country_label = f"{c_info.isd}-{c_info.name}" if c_info.isd else c_info.name
        schedule_tr.append(
            {
                "Sl. No.": len(schedule_tr) + 1,
                "Country Code": country_label,
                "Taxpayer Identification Number": config.taxpayer_tin_or_pan,
                "Total taxes paid outside India (total of (c) of Schedule FSI in respect of each country)": round_int(
                    vals["tax_paid"]
                ),
                "Total tax relief available (total of (e) of Schedule FSI in respect of each country)": round_int(
                    vals["relief"]
                ),
                "Tax Relief Claimed under section (specify 90, 90A or 91)": c_info.section,
            }
        )

    return schedule_fsi, schedule_tr, form_67_rows
