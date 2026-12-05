"""Tests for SEC EDGAR and REST Countries API enrichment clients."""

import io
import json
from unittest.mock import patch

from ibkr_tax_report.config import ApiConfig
from ibkr_tax_report.enrichment import CountryResolver, SecEdgarClient


class _FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_sec_edgar_enriches_address_and_preserves_ibkr_country(tmp_path):
    api_cfg = ApiConfig(enabled=True, cache_dir=str(tmp_path / "cache"))
    client = SecEdgarClient(api_cfg)

    tickers_payload = json.dumps({"0": {"cik_str": 1099590, "ticker": "MELI", "title": "MERCADOLIBRE INC"}}).encode()
    sub_payload = json.dumps(
        {
            "name": "MERCADOLIBRE INC",
            "addresses": {
                "business": {
                    "street1": "DR. LUIS BONAVITA 1294",
                    "street2": "OF. 1733, WTC FREE ZONE",
                    "city": "MONTEVIDEO",
                    "stateOrCountry": "X3",
                    "zipCode": "11300",
                }
            },
        }
    ).encode()

    def fake_urlopen(req, timeout=15):
        if "company_tickers.json" in req.full_url:
            return _FakeResp(tickers_payload)
        return _FakeResp(sub_payload)

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        meta = client.lookup_entity(
            symbol="MELI",
            ibkr_description="MERCADOLIBRE INC",
            ibkr_country_code="UY",
        )

    assert meta.symbol == "MELI"
    assert meta.country_code == "UY"
    assert meta.name == "MERCADOLIBRE INC"
    assert "MONTEVIDEO" in meta.address
    assert meta.zip_code == "11300"
    assert meta.source == "sec_edgar"

    # Subsequent run reads from sec_entities.json without calling urlopen
    client2 = SecEdgarClient(api_cfg)
    with patch("urllib.request.urlopen", side_effect=AssertionError("Should use local cache")):
        meta2 = client2.lookup_entity(
            symbol="MELI",
            ibkr_description="MERCADOLIBRE INC",
            ibkr_country_code="UY",
        )
    assert meta2.source == "sec_edgar_cache"
    assert meta2.address == meta.address
    assert meta2.zip_code == "11300"


def test_country_resolver_extracts_name_and_isd(tmp_path):
    api_cfg = ApiConfig(enabled=True, cache_dir=str(tmp_path / "cache"))
    resolver = CountryResolver(api_cfg)

    dataset = json.dumps(
        [
            {"cca2": "UY", "name": {"common": "Uruguay"}, "idd": {"root": "+5", "suffixes": ["98"]}},
            {"cca2": "US", "name": {"common": "United States"}, "idd": {"root": "+1", "suffixes": ["201", "202"]}},
        ]
    ).encode()

    def fake_urlopen(req, timeout=15):
        return _FakeResp(dataset)

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        uy = resolver.resolve("UY")
        us = resolver.resolve("US")

    assert uy.name == "URUGUAY"
    assert uy.isd == "598"
    assert us.name == "UNITED STATES OF AMERICA"
    assert us.isd == "2"
