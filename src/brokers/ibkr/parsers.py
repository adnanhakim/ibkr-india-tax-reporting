"""Parsers for IBKR Flex Query CSVs and Activity Statement CSVs."""

from __future__ import annotations

import csv
import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Dict, List, Tuple

from .models import ActivityInfo, FlexData
from ...utils import parse_ibkr_date, to_dec


def parse_flex_sections(csv_path: str) -> List[Tuple[List[str], List[Dict[str, str]]]]:
    """Split a multi-section IBKR Flex CSV into (headers, row_dicts) tuples."""
    with open(csv_path, "r", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))

    hdr_indices = [i for i, r in enumerate(rows) if r and r[0] == "ClientAccountID"]
    hdr_indices.append(len(rows))
    sections = []
    for idx in range(len(hdr_indices) - 1):
        hdr = rows[hdr_indices[idx]]
        data = [
            dict(zip(hdr, r))
            for r in rows[hdr_indices[idx] + 1 : hdr_indices[idx + 1]]
            if r and any(cell.strip() for cell in r)
        ]
        sections.append((hdr, data))
    return sections


def _parse_broker_address(address: str) -> Tuple[str, str]:
    """Extract postal/ZIP code and infer ISO-2 country code from broker address if possible."""
    if not address:
        return "", ""
    us_match = re.search(r",\s*([A-Z]{2})\s+(\d{5}(?:-\d{4})?)\s*$", address.strip())
    if us_match:
        return us_match.group(2), "US"
    zip_match = re.search(r"\b(\d{4,6}(?:-\d{4})?)\b\s*$", address.strip())
    return (zip_match.group(1) if zip_match else ""), ""


def parse_activity_statement(csv_path: str) -> ActivityInfo:
    """Parse broker, account, and prior-year ending cash from IBKR Activity Statement."""
    info = ActivityInfo()
    if not csv_path or not Path(csv_path).exists():
        return info

    with open(csv_path, "r", encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            if len(row) < 4:
                continue
            sec, kind = row[0], row[1]
            if sec == "Statement" and kind == "Data":
                if row[2] == "BrokerName":
                    info.broker_name = row[3].strip()
                elif row[2] == "BrokerAddress":
                    info.broker_address = row[3].strip()
            elif sec == "Account Information" and kind == "Data":
                if row[2] == "Account":
                    info.account_id = row[3].strip()
                elif row[2] == "Name":
                    info.account_holder = row[3].strip()
            elif sec == "Cash Report" and kind == "Data":
                if row[2] == "Ending Cash" and "Base Currency" in row[3]:
                    info.prior_ending_cash = row[4].strip()

    if info.broker_address:
        parsed_zip, parsed_cc = _parse_broker_address(info.broker_address)
        if parsed_zip:
            info.broker_zip = parsed_zip
        if parsed_cc:
            info.broker_country_code = parsed_cc
    return info


def load_flex_data(
    daily_valuations_csv: str,
    historical_transactions_csv: str,
    activity_info: ActivityInfo,
) -> FlexData:
    """Parse Daily Valuations and Historical Transactions Flex CSVs into FlexData."""
    dv_sections = parse_flex_sections(daily_valuations_csv)
    cash_report_rows, open_lots_rows, daily_price_rows = [], [], []
    for hdr, data in dv_sections:
        if "StartingCash" in hdr and "EndingCash" in hdr:
            cash_report_rows.extend(data)
        elif "MarkPrice" in hdr and "CostBasisMoney" in hdr:
            open_lots_rows.extend([r for r in data if r.get("LevelOfDetail") == "LOT"])
        elif "Date" in hdr and "Price" in hdr and "PriorMtmPnl" in hdr:
            daily_price_rows.extend(data)

    if not cash_report_rows:
        raise ValueError(f"No Cash Report section found in {daily_valuations_csv}")

    ht_sections = parse_flex_sections(historical_transactions_csv)
    trade_execs, closed_lots, corp_actions, cash_txs = [], [], [], []
    for hdr, data in ht_sections:
        if "TradeDate" in hdr and "Buy/Sell" in hdr:
            for r in data:
                if r.get("LevelOfDetail") == "EXECUTION":
                    trade_execs.append(r)
                elif r.get("LevelOfDetail") == "CLOSED_LOT":
                    closed_lots.append(r)
        elif "ActionDescription" in hdr and "Type" in hdr:
            corp_actions.extend(data)
        elif "DividendType" in hdr and "ExDate" in hdr:
            cash_txs.extend(data)

    cash_rep = cash_report_rows[0]
    account_id = cash_rep.get("ClientAccountID") or activity_info.account_id
    data_from_date = parse_ibkr_date(cash_rep["FromDate"])
    data_to_date = parse_ibkr_date(cash_rep["ToDate"])
    if data_from_date is None or data_to_date is None:
        raise ValueError("Cash Report FromDate/ToDate missing in Daily Valuations CSV")

    daily_prices: Dict[str, Dict[dt.date, Decimal]] = defaultdict(dict)
    for r in daily_price_rows:
        sym = r["Symbol"]
        d = parse_ibkr_date(r["Date"])
        p = to_dec(r["Price"])
        if d and p > 0:
            daily_prices[sym][d] = p

    return FlexData(
        account_id=account_id,
        data_from_date=data_from_date,
        data_to_date=data_to_date,
        starting_cash=to_dec(cash_rep["StartingCash"]),
        ending_cash_ibkr=to_dec(cash_rep["EndingCash"]),
        open_lots_rows=open_lots_rows,
        daily_prices=daily_prices,
        trade_execs=trade_execs,
        closed_lots=closed_lots,
        corp_actions=corp_actions,
        cash_txs=cash_txs,
    )
