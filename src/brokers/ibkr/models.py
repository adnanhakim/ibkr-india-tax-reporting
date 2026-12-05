"""IBKR-specific domain models."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, List


@dataclass
class ActivityInfo:
    """Metadata extracted from the IBKR prior-year Activity Statement (with IBKR defaults)."""

    broker_name: str = "Interactive Brokers LLC"
    broker_address: str = "Two Pickwick Plaza, Greenwich, CT 06830"
    broker_zip: str = "06830"
    broker_country_code: str = "US"
    account_id: str = ""
    account_holder: str = ""
    prior_ending_cash: str = "0"


@dataclass
class FlexData:
    """Parsed sections from IBKR Daily Valuations and Historical Transactions Flex CSVs."""

    account_id: str
    data_from_date: dt.date
    data_to_date: dt.date
    starting_cash: Decimal
    ending_cash_ibkr: Decimal
    open_lots_rows: List[Dict[str, str]] = field(default_factory=list)
    daily_prices: Dict[str, Dict[dt.date, Decimal]] = field(default_factory=dict)
    trade_execs: List[Dict[str, str]] = field(default_factory=list)
    closed_lots: List[Dict[str, str]] = field(default_factory=list)
    corp_actions: List[Dict[str, str]] = field(default_factory=list)
    cash_txs: List[Dict[str, str]] = field(default_factory=list)
