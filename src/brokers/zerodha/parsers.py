"""Parsers for Zerodha Tax P&L CSV and Equity Dividends CSV."""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import openpyxl


@dataclass
class ZerodhaData:
    """Parsed sections from Zerodha Tax P&L and Dividend CSVs."""

    client_id: str = ""
    client_name: str = ""
    pan: str = ""
    intraday_trades: List[Dict[str, str]] = field(default_factory=list)
    stcg_trades: List[Dict[str, str]] = field(default_factory=list)
    ltcg_trades: List[Dict[str, str]] = field(default_factory=list)
    mf_trades: List[Dict[str, str]] = field(default_factory=list)
    dividends: List[Dict[str, str]] = field(default_factory=list)


def _clean_row(row: List[str]) -> List[str]:
    """Strip whitespace and drop leading empty column common in Zerodha CSVs."""
    cleaned = [c.strip() for c in row]
    while cleaned and cleaned[0] == "":
        cleaned.pop(0)
    while cleaned and cleaned[-1] == "":
        cleaned.pop()
    return cleaned


def _parse_section_rows(rows: List[List[str]], start_idx: int) -> tuple[List[Dict[str, str]], int]:
    """Read header + data rows for a Zerodha table section until a blank line."""
    i = start_idx
    while i < len(rows) and not _clean_row(rows[i]):
        i += 1
    if i >= len(rows):
        return [], i
    headers = _clean_row(rows[i])
    i += 1
    records: List[Dict[str, str]] = []
    while i < len(rows):
        vals = _clean_row(rows[i])
        if not vals:
            break
        first = vals[0]
        if first.startswith("Total ") or first.startswith("Dividends are credited"):
            i += 1
            continue
        records.append(dict(zip(headers, vals)))
        i += 1
    return records, i


def _cell_to_str(val) -> str:
    if val is None:
        return ""
    if isinstance(val, dt.datetime):
        return val.date().isoformat()
    if isinstance(val, dt.date):
        return val.isoformat()
    return str(val).strip()


def _read_table_rows(file_path: str) -> List[List[str]]:
    """Read rows from a CSV or multi-sheet XLSX file."""
    p = Path(file_path)
    if p.suffix.lower() in (".xlsx", ".xlsm"):
        wb = openpyxl.load_workbook(p, data_only=True)
        all_rows: List[List[str]] = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                all_rows.append([_cell_to_str(c) for c in row])
            all_rows.append([])
        wb.close()
        return all_rows
    with open(p, "r", encoding="utf-8-sig") as f:
        return list(csv.reader(f))


def parse_zerodha_dividend_csv(csv_path: str) -> List[Dict[str, str]]:
    """Parse standalone Zerodha Equity Dividends CSV or XLSX."""
    if not csv_path or not Path(csv_path).exists():
        return []
    rows = _read_table_rows(csv_path)

    for idx, r in enumerate(rows):
        cleaned = _clean_row(r)
        if cleaned and cleaned[0] == "Symbol" and "Net Dividend Amount" in cleaned:
            records, _ = _parse_section_rows(rows, idx)
            return records
    return []


def parse_zerodha_tax_pnl_csv(
    tax_pnl_csv: Optional[str],
    dividend_csv: Optional[str] = None,
) -> ZerodhaData:
    """Parse Zerodha Tax P&L (CSV/XLSX) and optional standalone Dividend (CSV/XLSX)."""
    data = ZerodhaData()
    if tax_pnl_csv and Path(tax_pnl_csv).exists():
        rows = _read_table_rows(tax_pnl_csv)

        i = 0
        while i < len(rows):
            cleaned = _clean_row(rows[i])
            if not cleaned:
                i += 1
                continue
            head = cleaned[0]
            if head == "Client ID" and len(cleaned) >= 2 and not data.client_id:
                data.client_id = cleaned[1]
            elif head == "Client Name" and len(cleaned) >= 2 and not data.client_name:
                data.client_name = cleaned[1]
            elif head == "PAN" and len(cleaned) >= 2 and not data.pan:
                data.pan = cleaned[1]
            elif head == "Equity - Intraday":
                recs, i = _parse_section_rows(rows, i + 1)
                data.intraday_trades.extend(recs)
                continue
            elif head == "Equity - Short Term":
                recs, i = _parse_section_rows(rows, i + 1)
                data.stcg_trades.extend(recs)
                continue
            elif head == "Equity - Long Term":
                recs, i = _parse_section_rows(rows, i + 1)
                data.ltcg_trades.extend(recs)
                continue
            elif head == "Mutual Funds":
                recs, i = _parse_section_rows(rows, i + 1)
                data.mf_trades.extend(recs)
                continue
            elif head.startswith("Equity Dividends from"):
                recs, i = _parse_section_rows(rows, i + 1)
                if not data.dividends:
                    data.dividends.extend(recs)
                continue
            i += 1

    if dividend_csv:
        standalone_divs = parse_zerodha_dividend_csv(dividend_csv)
        if standalone_divs:
            data.dividends = standalone_divs

    return data
