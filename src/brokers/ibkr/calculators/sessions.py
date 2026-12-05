"""Holding session splitter for Schedule FA Table A3."""

from __future__ import annotations

import datetime as dt
from typing import List, Optional


def split_lots_into_holding_sessions(lots: List[dict]) -> List[List[dict]]:
    """
    Group lots of a single symbol into continuous holding sessions.

    If the position drops to 0 (all held lots closed before the next lot is acquired),
    a new session starts.
    """
    sorted_lots = sorted(lots, key=lambda x: (x["acq_date"], x["close_date"] or dt.date.max))
    sessions: List[List[dict]] = []
    cur_session: List[dict] = []
    cur_max_end: Optional[dt.date] = None  # None represents OPEN (still held)

    for lot in sorted_lots:
        if not cur_session:
            cur_session = [lot]
            cur_max_end = lot["close_date"]
            continue

        if cur_max_end is None or lot["acq_date"] <= cur_max_end:
            cur_session.append(lot)
            if lot["close_date"] is None:
                cur_max_end = None
            elif cur_max_end is not None and lot["close_date"] > cur_max_end:
                cur_max_end = lot["close_date"]
        else:
            sessions.append(cur_session)
            cur_session = [lot]
            cur_max_end = lot["close_date"]

    if cur_session:
        sessions.append(cur_session)
    return sessions
