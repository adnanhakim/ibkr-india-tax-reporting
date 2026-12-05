"""Formatted multi-sheet Excel (.xlsx) workbook exporter."""

from __future__ import annotations

from typing import List, Tuple

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


def export_workbook(sheets: List[Tuple[str, List[dict]]], output_path: str) -> None:
    """Write all tax schedule and audit sheets to a styled Excel workbook."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    peak_fill = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
    thin_border = Border(
        left=Side(style="thin", color="D9D9D9"),
        right=Side(style="thin", color="D9D9D9"),
        top=Side(style="thin", color="D9D9D9"),
        bottom=Side(style="thin", color="D9D9D9"),
    )

    for sheet_name, rows_data in sheets:
        ws = wb.create_sheet(title=sheet_name[:31])
        df = pd.DataFrame(rows_data)
        if df.empty:
            ws.append(["No records in reporting window"])
            continue

        ws.append(list(df.columns))
        for col_idx in range(1, len(df.columns) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = thin_border

        for r_idx, row_vals in enumerate(df.itertuples(index=False, name=None), start=2):
            ws.append(list(row_vals))
            is_peak_row = sheet_name == "Audit_Daily_Cash_Ledger" and row_vals[-1] == "YES"
            for c_idx, val in enumerate(row_vals, start=1):
                cell = ws.cell(row=r_idx, column=c_idx)
                cell.border = thin_border
                if is_peak_row:
                    cell.fill = peak_fill
                if isinstance(val, float):
                    col_name = df.columns[c_idx - 1]
                    cell.number_format = (
                        "0.0000" if ("Qty" in col_name or "Quantity" in col_name) else "#,##0.00"
                    )
                elif isinstance(val, int) and not isinstance(val, bool):
                    col_name = df.columns[c_idx - 1]
                    if col_name not in ("Sl. No.", "Session", "Lots_in_Session", "Holding_Days"):
                        cell.number_format = "#,##0"

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for col_idx, col_name in enumerate(df.columns, start=1):
            max_len = max([len(str(col_name))] + [len(str(v)) for v in df[col_name].head(100)])
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 3, 12), 45)

    wb.save(output_path)
