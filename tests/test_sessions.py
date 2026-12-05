"""Tests for holding session splitting logic."""

import datetime as dt

from src.brokers.ibkr.calculators.sessions import split_lots_into_holding_sessions


def test_split_lots_continuous_and_reentry():
    lots = [
        {"acq_date": dt.date(2026, 1, 10), "close_date": dt.date(2026, 3, 1)},
        {"acq_date": dt.date(2026, 2, 1), "close_date": dt.date(2026, 4, 1)},
        # Position drops to 0 on 2026-04-01; re-entry on 2026-05-01 starts session 2
        {"acq_date": dt.date(2026, 5, 1), "close_date": None},
    ]
    sessions = split_lots_into_holding_sessions(lots)
    assert len(sessions) == 2
    assert len(sessions[0]) == 2
    assert len(sessions[1]) == 1
    assert sessions[1][0]["close_date"] is None
