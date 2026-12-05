"""Country metadata resolver using Indian ITR country codes + mledoze/countries dataset."""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..config import ApiConfig
from ..models import CountryMetadata

logger = logging.getLogger(__name__)

COUNTRIES_JSON_URL = "https://raw.githubusercontent.com/mledoze/countries/master/countries.json"
ITR_COUNTRY_CODES_PATH = Path(__file__).resolve().parent.parent / "data" / "itr_country_codes.json"


class CountryResolver:
    """Resolves ISO-2 country codes to Indian ITR country code/name and DTAA metadata."""

    def __init__(
        self,
        api_config: ApiConfig,
        dtaa_overrides: Optional[Dict[str, Dict[str, str]]] = None,
    ):
        self.enabled = api_config.enabled
        self.timeout = api_config.timeout_seconds
        self.refresh_cache = api_config.refresh_cache
        self.cache_dir = Path(api_config.cache_dir)
        self.dtaa_overrides = dtaa_overrides or {}
        self._index: Optional[Dict[str, Dict[str, Any]]] = None
        self._itr_by_code: Optional[Dict[str, str]] = None
        self._itr_by_name: Optional[Dict[str, Tuple[str, str]]] = None
        self._mem_cache: Dict[str, CountryMetadata] = {}

    def _load_itr_codes(self) -> Tuple[Dict[str, str], Dict[str, Tuple[str, str]]]:
        if self._itr_by_code is not None and self._itr_by_name is not None:
            return self._itr_by_code, self._itr_by_name

        by_code: Dict[str, str] = {}
        by_name: Dict[str, Tuple[str, str]] = {}
        if ITR_COUNTRY_CODES_PATH.exists():
            try:
                with ITR_COUNTRY_CODES_PATH.open("r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    for itr_code, itr_name in raw.items():
                        c_str = str(itr_code).strip()
                        n_str = str(itr_name).strip()
                        by_code[c_str] = n_str
                        by_name[n_str.upper()] = (c_str, n_str)
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("Failed to load %s: %s", ITR_COUNTRY_CODES_PATH, exc)

        self._itr_by_code = by_code
        self._itr_by_name = by_name
        return by_code, by_name

    def _load_index(self) -> Dict[str, Dict[str, Any]]:
        if self._index is not None:
            return self._index

        cache_path = self.cache_dir / "countries.json"
        raw_list: Optional[List[Dict[str, Any]]] = None

        if not self.refresh_cache and cache_path.exists():
            age_seconds = time.time() - cache_path.stat().st_mtime
            if age_seconds <= 30 * 86400:
                try:
                    with cache_path.open("r", encoding="utf-8") as f:
                        data = json.load(f)
                        if isinstance(data, list):
                            raw_list = data
                except (OSError, json.JSONDecodeError):
                    pass

        if raw_list is None and self.enabled:
            req = urllib.request.Request(
                COUNTRIES_JSON_URL, headers={"User-Agent": "IBKRTaxReporter/1.0"}
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    if isinstance(data, list):
                        raw_list = data
                        try:
                            cache_path.parent.mkdir(parents=True, exist_ok=True)
                            with cache_path.open("w", encoding="utf-8") as f:
                                json.dump(data, f)
                        except OSError:
                            pass
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
                logger.warning("Countries dataset request failed: %s", exc)

        index: Dict[str, Dict[str, Any]] = {}
        if raw_list:
            for item in raw_list:
                cca2 = str(item.get("cca2") or "").upper().strip()
                if cca2:
                    index[cca2] = item
        self._index = index
        return index

    @staticmethod
    def _extract_isd(idd: Dict[str, Any]) -> str:
        root = str(idd.get("root") or "").strip()
        suffixes = idd.get("suffixes") or []
        if not root:
            return ""
        if len(suffixes) == 1:
            return f"{root}{suffixes[0]}".lstrip("+")
        return root.lstrip("+")

    def _match_itr_country(
        self, common_name: str, official_name: str, isd: str
    ) -> Optional[Tuple[str, str]]:
        by_code, by_name = self._load_itr_codes()
        for candidate in (official_name, common_name):
            key = candidate.upper().strip()
            if key in by_name:
                return by_name[key]

        # Substring fallback for entries like "REPUBLIC OF KOREA (SOUTH KOREA)"
        for candidate in (common_name, official_name):
            cand_up = candidate.upper().strip()
            if not cand_up:
                continue
            for itr_name_up, pair in by_name.items():
                if cand_up in itr_name_up:
                    return pair

        # ISD fallback if the ITR code exists and name shares a prefix
        if isd and isd in by_code:
            return isd, by_code[isd]
        return None

    def resolve(self, country_code: str) -> CountryMetadata:
        """Resolve an ISO-2 country code into CountryMetadata using ITR country codes."""
        code = (country_code or "").upper().strip()
        if not code:
            return CountryMetadata(code="", name="", isd="")

        if code in self._mem_cache:
            return self._mem_cache[code]

        common_name = code
        official_name = code
        isd = ""
        entry = self._load_index().get(code)
        if entry:
            name_obj = entry.get("name") or {}
            common_name = str(name_obj.get("common") or code).strip()
            official_name = str(name_obj.get("official") or common_name).strip()
            isd = self._extract_isd(entry.get("idd") or {})

        name = common_name
        itr_match = self._match_itr_country(common_name, official_name, isd)
        if itr_match:
            isd, name = itr_match

        ov = self.dtaa_overrides.get(code, {})
        meta = CountryMetadata(
            code=code,
            name=ov.get("name", name),
            isd=ov.get("isd", isd),
            dtaa_div_article=ov.get("dtaa_div_article", "Article 10"),
            dtaa_cg_article=ov.get("dtaa_cg_article", "Article 13"),
            section=ov.get("section", "90"),
        )
        self._mem_cache[code] = meta
        return meta
