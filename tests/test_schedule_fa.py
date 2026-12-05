"""Tests for stock-split quantity adjustments in Schedule FA Table A3."""

import datetime as dt
from decimal import Decimal

from src.brokers.ibkr.calculators.schedule_fa import (
    _adjusted_lot_qty_on_date,
    _extract_splits_by_symbol,
)


def test_forward_split_adjusts_pre_split_qty():
    corp_actions = [
        {
            "Symbol": "IBKR",
            "Type": "FS",
            "Report Date": "2025-06-18",
            "ActionDescription": "IBKR(US45841N1072) SPLIT 4 FOR 1 (IBKR, INTERACTIVE BROKERS GRO-CL A)",
        }
    ]
    splits = _extract_splits_by_symbol(corp_actions)
    assert splits["IBKR"] == [(dt.date(2025, 6, 18), Decimal("4"))]

    lot = {"qty": Decimal("0.4656"), "qty_as_of": dt.date(2025, 12, 31)}
    # Before split: 0.4656 / 4 = 0.1164
    assert _adjusted_lot_qty_on_date(lot, dt.date(2025, 6, 6), splits["IBKR"]) == Decimal("0.1164")
    # On/after split: stays 0.4656
    assert _adjusted_lot_qty_on_date(lot, dt.date(2025, 6, 18), splits["IBKR"]) == Decimal("0.4656")
    assert _adjusted_lot_qty_on_date(lot, dt.date(2025, 11, 3), splits["IBKR"]) == Decimal("0.4656")
