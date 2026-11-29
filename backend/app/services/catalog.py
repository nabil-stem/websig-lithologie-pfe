"""Thin service over geocore.acquisition: settings, credentials status, JSON-friendly results."""

from __future__ import annotations

import json
from dataclasses import asdict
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
           max_pair_gap_days: float) -> dict:
    session = http_session()
    emit = (search_emit(bbox, date_from, date_to, max_cloud=max_cloud, session=session)
            if "EMIT" in sensors else [])
    s2 = (search_s2(bbox, date_from, date_to, max_cloud=max_cloud, session=session)
          if "SENTINEL2" in sensors else [])
    pairs = (recommend_pairs(emit, s2, max_gap_days=max_pair_gap_days, bbox=bbox)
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
