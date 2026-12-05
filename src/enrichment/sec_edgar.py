"""SEC EDGAR API client with a single local JSON cache for resolved entity metadata."""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

from ..config import ApiConfig
from ..models import EntityMetadata

logger = logging.getLogger(__name__)

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"


class SecEdgarClient:
    """Queries SEC EDGAR API and caches resolved ticker metadata in a single JSON file."""

    def __init__(self, api_config: ApiConfig):
        self.enabled = api_config.enabled
        self.user_agent = api_config.sec_edgar_user_agent
        self.timeout = api_config.timeout_seconds
        self.refresh_cache = api_config.refresh_cache
        self.cache_dir = Path(api_config.cache_dir)
        self.entities_cache_path = self.cache_dir / "sec_entities.json"
        self._entities_cache: Optional[Dict[str, Dict[str, str]]] = None
        self._ticker_map: Optional[Dict[str, str]] = None
        self._last_request_ts: float = 0.0

    def _rate_limit(self) -> None:
        elapsed = time.monotonic() - self._last_request_ts
        if elapsed < 0.15:
            time.sleep(0.15 - elapsed)
        self._last_request_ts = time.monotonic()

    def _fetch_json(self, url: str) -> Optional[Dict[str, Any]]:
        if not self.enabled:
            return None
        self._rate_limit()
        req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
            logger.warning("SEC EDGAR request failed for %s: %s", url, exc)
            return None

    def _load_entities_cache(self) -> Dict[str, Dict[str, str]]:
        if self._entities_cache is not None:
            return self._entities_cache
        if not self.refresh_cache and self.entities_cache_path.exists():
            try:
                with self.entities_cache_path.open("r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        self._entities_cache = data
                        return data
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("Failed to read %s: %s", self.entities_cache_path, exc)
        self._entities_cache = {}
        return self._entities_cache

    def _save_entities_cache(self) -> None:
        if self._entities_cache is None:
            return
        try:
            self.entities_cache_path.parent.mkdir(parents=True, exist_ok=True)
            with self.entities_cache_path.open("w", encoding="utf-8") as f:
                json.dump(self._entities_cache, f, indent=2, sort_keys=True)
        except OSError as exc:
            logger.warning("Failed to write %s: %s", self.entities_cache_path, exc)

    def _get_ticker_map(self) -> Dict[str, str]:
        if self._ticker_map is not None:
            return self._ticker_map

        tickers_cache_path = self.cache_dir / "sec_company_tickers.json"
        raw: Optional[Dict[str, Any]] = None
        if not self.refresh_cache and tickers_cache_path.exists():
            age_seconds = time.time() - tickers_cache_path.stat().st_mtime
            if age_seconds <= 7 * 86400:
                try:
                    with tickers_cache_path.open("r", encoding="utf-8") as f:
                        raw = json.load(f)
                except (OSError, json.JSONDecodeError):
                    raw = None

        if raw is None:
            raw = self._fetch_json(SEC_TICKERS_URL)
            if raw is not None:
                try:
                    tickers_cache_path.parent.mkdir(parents=True, exist_ok=True)
                    with tickers_cache_path.open("w", encoding="utf-8") as f:
                        json.dump(raw, f)
                except OSError:
                    pass

        mapping: Dict[str, str] = {}
        if raw:
            for entry in raw.values():
                ticker = str(entry.get("ticker", "")).upper().strip()
                cik_int = entry.get("cik_str")
                if ticker and cik_int is not None:
                    mapping[ticker] = str(cik_int).zfill(10)
        self._ticker_map = mapping
        return mapping

    @staticmethod
    def _format_address(addr_obj: Dict[str, Any]) -> tuple[str, str]:
        parts = [
            str(addr_obj.get("street1") or "").strip(),
            str(addr_obj.get("street2") or "").strip(),
            str(addr_obj.get("city") or "").strip(),
            str(addr_obj.get("stateOrCountry") or "").strip(),
        ]
        address = ", ".join(p for p in parts if p)
        zip_code = str(addr_obj.get("zipCode") or "").strip()
        return address, zip_code

    def lookup_entity(
        self,
        symbol: str,
        ibkr_description: str,
        ibkr_country_code: str,
        overrides: Optional[Dict[str, Dict[str, str]]] = None,
    ) -> EntityMetadata:
        """Resolve entity name, address, and ZIP from local JSON cache or SEC EDGAR API."""
        sym_upper = symbol.upper().strip()
        if overrides and sym_upper in overrides:
            ov = overrides[sym_upper]
            return EntityMetadata(
                symbol=sym_upper,
                name=ov.get("name") or ibkr_description or sym_upper,
                country_code=ov.get("country") or ibkr_country_code,
                address=ov.get("address", ""),
                zip_code=ov.get("zip", ""),
                source="config_override",
            )

        entities = self._load_entities_cache()
        if sym_upper in entities:
            cached = entities[sym_upper]
            return EntityMetadata(
                symbol=sym_upper,
                name=cached.get("name") or ibkr_description or sym_upper,
                country_code=ibkr_country_code,
                address=cached.get("address", ""),
                zip_code=cached.get("zip_code", ""),
                source="sec_edgar_cache",
            )

        ticker_map = self._get_ticker_map()
        cik = ticker_map.get(sym_upper) or ticker_map.get(sym_upper.replace(".", "-"))
        if cik:
            sub = self._fetch_json(SEC_SUBMISSIONS_URL.format(cik=cik))
            if sub:
                name = str(sub.get("name") or "").strip() or ibkr_description or sym_upper
                addresses = sub.get("addresses") or {}
                biz = addresses.get("business") or {}
                mail = addresses.get("mailing") or {}
                addr_str, zip_code = self._format_address(biz)
                if not addr_str:
                    addr_str, zip_code = self._format_address(mail)

                entities[sym_upper] = {
                    "cik": cik,
                    "name": name,
                    "address": addr_str,
                    "zip_code": zip_code,
                }
                self._save_entities_cache()
                return EntityMetadata(
                    symbol=sym_upper,
                    name=name,
                    country_code=ibkr_country_code,
                    address=addr_str,
                    zip_code=zip_code,
                    source="sec_edgar",
                )

        return EntityMetadata(
            symbol=sym_upper,
            name=ibkr_description or sym_upper,
            country_code=ibkr_country_code,
            address="",
            zip_code="",
            source="ibkr_only",
        )
