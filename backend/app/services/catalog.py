"""Thin service over geocore.acquisition: settings, credentials status, JSON-friendly results."""

from __future__ import annotations

import json
import math
from dataclasses import asdict
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import requests

from app.core.config import get_settings
from geocore.acquisition.cmr_emit import search_emit
from geocore.acquisition.pairs import recommend_pairs
from geocore.acquisition.stac_s2 import search_s2

SITES_FILE = Path(__file__).resolve().parents[1] / "resources" / "sites.json"
USER_AGENT = "websig-lithologie/0.1 (EMINES PFE)"


@lru_cache
def load_sites() -> dict[str, dict]:
    return json.loads(SITES_FILE.read_text("utf-8"))


def http_session() -> requests.Session:
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    return session


def earthdata_status() -> str:
    """'token' | 'netrc' | 'missing' — never exposes the secret itself."""
    if get_settings().earthdata_token is not None:
        return "token"
    home = Path.home()
    if any((home / name).exists() for name in (".netrc", "_netrc")):
        return "netrc"
    return "missing"


def search(bbox, date_from: str, date_to: str, *, max_cloud: float, sensors: list[str],
           min_emit_coverage: float = 80.0, s2_window_days: float = 5.0,
           s2_max_window_days: float = 10.0) -> dict:
    session = http_session()
    emit = (search_emit(bbox, date_from, date_to, max_cloud=max_cloud, session=session)
            if "EMIT" in sensors else [])
    # Sentinel-2 is searched with a margin so EMIT dates near the period edges still get their
    # full composite window.
    margin = timedelta(days=math.ceil(s2_max_window_days))
    s2_from = (date.fromisoformat(date_from) - margin).isoformat()
    s2_to = (date.fromisoformat(date_to) + margin).isoformat()
    s2 = (search_s2(bbox, s2_from, s2_to, max_cloud=max_cloud, session=session)
          if "SENTINEL2" in sensors else [])
    pairs = (recommend_pairs(emit, s2, bbox=bbox, min_emit_coverage=min_emit_coverage,
                             window_days=s2_window_days, max_window_days=s2_max_window_days)
             if emit and s2 else [])
    return {
        "emit": [{**_public(asdict(g)), "requires_auth": True} for g in emit],
        "sentinel2": [{**_public(asdict(i)), "requires_auth": False} for i in s2],
        "pairs": [asdict(p) for p in pairs],
    }


def _public(d: dict) -> dict:
    # Internal URLs/checksums stay server-side; the UI only needs what it displays.
    hidden = {"data_url", "checksum", "checksum_algorithm", "assets", "size_exact", "concept_id"}
    return {k: v for k, v in d.items() if k not in hidden}
