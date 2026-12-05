"""Shared domain models across brokers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class EntityMetadata:
    """Resolved entity details for Schedule FA Table A3."""

    symbol: str
    name: str
    country_code: str
    address: str
    zip_code: str
    source: str = "ibkr"


@dataclass
class CountryMetadata:
    """Resolved country name, ITR/ISD code, and India DTAA defaults."""

    code: str
    name: str
    isd: str
    dtaa_div_article: str = "Article 10"
    dtaa_cg_article: str = "Article 13"
    section: str = "90"
