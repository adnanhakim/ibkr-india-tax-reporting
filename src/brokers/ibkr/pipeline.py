"""End-to-end IBKR tax report generation pipeline."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Dict, List, Tuple

from ...config import TaxConfig
from ...enrichment import CountryResolver, SecEdgarClient
from ...exporter import export_workbook
from ...fx import SbiTtbrLookup, resolve_sbi_tt_rates_csv
from ...models import EntityMetadata
from ...utils import parse_ibkr_date, round2, to_dec
from .calculators import (
    build_daily_cash_ledger,
    build_div_wht_audit,
    build_fa_table_a2,
    build_fa_table_a3,
    build_fsi_tr_form67,
    build_schedule_cg,
    enrich_closed_lots,
)
from .models import FlexData
from .parsers import load_flex_data, parse_activity_statement


def _collect_entity_metadata(
    flex_data: FlexData,
    config: TaxConfig,
    sec_client: SecEdgarClient,
) -> Dict[str, EntityMetadata]:
    """Collect unique symbols from IBKR data and enrich via SEC EDGAR."""
    sym_ibkr: Dict[str, Tuple[str, str]] = {}
    for row in flex_data.open_lots_rows + flex_data.closed_lots + flex_data.cash_txs:
        sym = (row.get("Symbol") or "").strip()
        if not sym:
            continue
        desc = (row.get("Description") or "").strip()
        country = (row.get("IssuerCountryCode") or "").strip()
        prev_desc, prev_country = sym_ibkr.get(sym, ("", ""))
        sym_ibkr[sym] = (prev_desc or desc, prev_country or country)

    return {
        sym: sec_client.lookup_entity(
            symbol=sym,
            ibkr_description=desc,
            ibkr_country_code=country,
            overrides=config.entity_overrides,
        )
        for sym, (desc, country) in sorted(sym_ibkr.items())
    }


def run_ibkr_pipeline(config: TaxConfig) -> List[Tuple[str, List[dict]]]:
    """Run the full IBKR-to-India-Tax-Schedules pipeline and export the Excel workbook."""
    ibkr_files = config.ibkr.files
    sbi_csv = resolve_sbi_tt_rates_csv(ibkr_files.sbi_tt_rates_csv, config.api)
    fx = SbiTtbrLookup(sbi_csv)
    prior_csv = ibkr_files.prior_year_activity_csv
    has_prior_activity = bool(prior_csv and Path(prior_csv).exists())
    act_info = parse_activity_statement(prior_csv or "")
    flex_data = load_flex_data(
        ibkr_files.daily_valuations_csv,
        ibkr_files.historical_transactions_csv,
        act_info,
    )

    sec_client = SecEdgarClient(config.api)
    country_resolver = CountryResolver(config.api, dtaa_overrides=config.dtaa_overrides)
    entity_meta = _collect_entity_metadata(flex_data, config, sec_client)

    enriched_closed = enrich_closed_lots(flex_data)
    daily_cash_audit, peak_nav_rec, closing_rec, running_cash, cash_reconcile_diff = (
        build_daily_cash_ledger(flex_data, enriched_closed, config, fx)
    )
    div_wht_audit, cy_gross_div_by_sym_date = build_div_wht_audit(
        flex_data, config, fx, entity_meta
    )
    fa_table_a3, session_peak_audit, missing_addr_syms, unique_sym_count = build_fa_table_a3(
        flex_data,
        enriched_closed,
        cy_gross_div_by_sym_date,
        config,
        fx,
        entity_meta,
        country_resolver,
    )

    tot_cy_div_inr = sum(
        (
            to_dec(r["FA_Amount_INR"])
            for r in div_wht_audit
            if r["In_CY_FA"] == "YES" and r["Type"] in ("Dividends", "Payment In Lieu Of Dividends")
        ),
        Decimal("0"),
    )
    tot_cy_sale_inr = sum(
        (
            to_dec(r["Total gross proceeds from sale or redemption of investment during the period"])
            for r in fa_table_a3
        ),
        Decimal("0"),
    )
    fa_table_a2 = build_fa_table_a2(
        act_info,
        flex_data,
        config,
        peak_nav_rec,
        closing_rec,
        tot_cy_div_inr,
        tot_cy_sale_inr,
        country_resolver,
    )

    schedule_cg = build_schedule_cg(enriched_closed, config, fx, entity_meta)
    schedule_fsi, schedule_tr, form_67_rows = build_fsi_tr_form67(
        div_wht_audit, schedule_cg, config, country_resolver
    )

    account_open_dt = parse_ibkr_date(config.ibkr.account_open_date)
    opened_this_year = account_open_dt is not None and account_open_dt >= config.cy_start

    warnings: List[str] = []
    if flex_data.data_to_date < config.cy_end:
        warnings.append(
            f"IBKR Flex data ends on {flex_data.data_to_date.isoformat()} "
            f"(before 31-Dec-{config.calendar_year}). Re-export for final filing."
        )
    if flex_data.data_to_date < config.financial_year_end:
        warnings.append(
            f"IBKR Flex data does not yet cover Jan-Mar of FY end ({config.financial_year_end.isoformat()})."
        )
    if not has_prior_activity and not opened_this_year:
        warnings.append(
            f"prior_year_activity_csv was not provided (or not found). Since the account was not opened in "
            f"{config.calendar_year} (or account_open_date is unset), provide the 31-Dec-{config.calendar_year - 1} "
            f"Activity Statement CSV to cross-verify Starting Cash ({float(flex_data.starting_cash)})."
        )
    if missing_addr_syms:
        warnings.append(
            "Address/ZIP not found in SEC EDGAR (add to entity_overrides in config.json if needed): "
            f"{', '.join(sorted(missing_addr_syms))}"
        )
    if config.taxpayer_tin_or_pan == "YOUR_PAN_HERE":
        warnings.append("Update taxpayer_tin_or_pan in config.json before filing.")
    if not config.ibkr.account_open_date:
        warnings.append("Update ibkr.account_open_date in config.json before filing.")

    if has_prior_activity:
        starting_cash_notes = (
            f"Activity Statement 31-Dec-{config.calendar_year - 1}: {act_info.prior_ending_cash}"
        )
    elif opened_this_year:
        starting_cash_notes = (
            f"Account opened in {config.calendar_year} ({account_open_dt.isoformat()}); "
            "no prior-year Activity Statement required."
        )
    else:
        starting_cash_notes = (
            f"Prior-year Activity Statement not provided; StartingCash ({float(flex_data.starting_cash)}) "
            "taken from Flex Daily Valuations only (unverified)."
        )

    summary_rows = [
        {
            "Metric": "IBKR Account ID",
            "Value": flex_data.account_id,
            "Notes": act_info.broker_name,
        },
        {
            "Metric": "Data Coverage Window",
            "Value": f"{flex_data.data_from_date} to {flex_data.data_to_date}",
            "Notes": (
                f"Schedule FA CY: {config.calendar_year} | "
                f"FSI/CG FY: {config.financial_year_start} to {config.financial_year_end}"
            ),
        },
        {
            "Metric": "Cash Reconciliation - Starting Cash (USD)",
            "Value": float(flex_data.starting_cash),
            "Notes": starting_cash_notes,
        },
        {
            "Metric": "Cash Reconciliation - Reconstructed Ending Cash (USD)",
            "Value": float(running_cash),
            "Notes": f"IBKR EndingCash: {float(flex_data.ending_cash_ibkr)}",
        },
        {
            "Metric": "Cash Reconciliation Difference (USD)",
            "Value": float(cash_reconcile_diff),
            "Notes": "PASS (Exact Match)" if abs(cash_reconcile_diff) < Decimal("0.0001") else "CHECK DISCREPANCY",
        },
        {
            "Metric": "Table A2 - Peak Account NAV (INR)",
            "Value": peak_nav_rec["Total_NAV_INR"],
            "Notes": (
                f"Date: {peak_nav_rec['Date']} | "
                f"USD: {round2(to_dec(peak_nav_rec['Total_NAV_USD']))} @ TTBR {peak_nav_rec['SBI_TTBR']}"
            ),
        },
        {
            "Metric": "Table A2 - Closing Account NAV (INR)",
            "Value": closing_rec["Total_NAV_INR"],
            "Notes": (
                f"Date: {closing_rec['Date']} | "
                f"USD: {round2(to_dec(closing_rec['Total_NAV_USD']))} @ TTBR {closing_rec['SBI_TTBR']}"
            ),
        },
        {
            "Metric": "Table A3 - Total Symbol Sessions Reported",
            "Value": len(fa_table_a3),
            "Notes": (
                f"Unique Symbols: {unique_sym_count} | "
                f"Open Sessions: {sum(1 for r in fa_table_a3 if r['Status'] == 'OPEN')} | "
                f"Closed Sessions: {sum(1 for r in fa_table_a3 if r['Status'] == 'CLOSED')}"
            ),
        },
        {
            "Metric": "Table A3 - Total Closing Equity Value (INR)",
            "Value": round2(sum((to_dec(r["Closing balance"]) for r in fa_table_a3), Decimal("0"))),
            "Notes": "Sum of unsold open positions",
        },
        {
            "Metric": "Schedule CG - Net Capital Gain/Loss in FY (INR)",
            "Value": round2(sum((to_dec(r["Capital_Gain_Loss_INR"]) for r in schedule_cg), Decimal("0"))),
            "Notes": f"{len(schedule_cg)} closed lot(s) in FY",
        },
        {
            "Metric": "Schedule FSI - Total Positive Foreign Income (INR)",
            "Value": round2(
                sum(
                    (to_dec(r["Income from outside India (included in Part B-TI)"]) for r in schedule_fsi),
                    Decimal("0"),
                )
            ),
            "Notes": "Dividends + positive Capital Gains",
        },
        {
            "Metric": "Schedule TR / Form 67 - Total Foreign Tax Paid (INR)",
            "Value": round2(
                sum(
                    (
                        to_dec(
                            r[
                                "Total taxes paid outside India (total of (c) of Schedule FSI in respect of each country)"
                            ]
                        )
                        for r in schedule_tr
                    ),
                    Decimal("0"),
                )
            ),
            "Notes": "Converted at Rule 128 TTBR",
        },
        {
            "Metric": "Schedule TR / Form 67 - Total Relief Claimed (INR)",
            "Value": round2(
                sum(
                    (
                        to_dec(
                            r[
                                "Total tax relief available (total of (e) of Schedule FSI in respect of each country)"
                            ]
                        )
                        for r in schedule_tr
                    ),
                    Decimal("0"),
                )
            ),
            "Notes": "Lower of Foreign Tax Paid or Indian Tax Payable",
        },
    ]
    for i, w in enumerate(warnings, 1):
        summary_rows.append({"Metric": f"Action / Warning {i}", "Value": w, "Notes": "Review before final ITR filing"})

    sheets = [
        ("Summary_Reconciliation", summary_rows),
        ("FA_Table_A2_Custodial", fa_table_a2),
        ("FA_Table_A3_Equity", fa_table_a3),
        ("Schedule_CG", schedule_cg),
        ("Schedule_FSI", schedule_fsi),
        ("Schedule_TR", schedule_tr),
        ("Form_67_Form_44", form_67_rows),
        ("Audit_Daily_Cash_Ledger", daily_cash_audit),
        ("Audit_Symbol_Peak_Calc", session_peak_audit),
        ("Audit_Dividends_WHT", div_wht_audit),
    ]

    export_workbook(sheets, ibkr_files.output_excel_xlsx)
    return sheets
