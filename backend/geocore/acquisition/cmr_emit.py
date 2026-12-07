"""EMIT L3 reflectance granule search through NASA CMR (public, no authentication)."""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath
from urllib.parse import urlsplit

import requests
from shapely.geometry import Polygon, box, mapping, shape
from shapely.ops import unary_union

logger = logging.getLogger(__name__)

CMR_GRANULES_JSON = "https://cmr.earthdata.nasa.gov/search/granules.json"
CMR_GRANULES_UMM = "https://cmr.earthdata.nasa.gov/search/granules.umm_json"
PAGE_SIZE = 200
MAX_PAGES = 50
UMM_BATCH = 100
TIMEOUT_S = (15.0, 60.0)
_SIZE_UNITS = {"B": 1, "BYTES": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4,
               "PB": 1024**5}


@dataclass
class EmitGranule:
    id: str
    datetime: str
    cloud_cover: float | None
    footprint: dict  # GeoJSON Polygon (or MultiPolygon if CMR gives several), lon/lat
    coverage_pct: float  # % of the query bbox covered by the footprint
    data_url: str | None  # reflectance .nc
    size_bytes: int | None
    checksum: str | None
    checksum_algorithm: str | None
    # Additive field: True only when size_bytes is an exact byte count (UMM-G SizeInBytes or a
    # byte unit). Sizes derived from MB values are rounded and must not be used for strict checks.
    size_exact: bool = False
    # CMR concept id (e.g. G4379652583-LPCLOUD), used for the UMM-G checksum lookup. `id` is the
    # human-readable granule name (EMIT_L3_RFL_002_20231127T140054) used across the application.
    concept_id: str | None = None


# --- helpers shared with stac_s2 / pairs -------------------------------------------------------

def validate_bbox(bbox) -> tuple[float, float, float, float]:
    """Return (west, south, east, north) as floats, rejecting degenerate or non-finite boxes."""
    if len(bbox) != 4:
        raise ValueError("bbox must contain four coordinates (west, south, east, north)")
    west, south, east, north = (float(value) for value in bbox)
    if not all(math.isfinite(value) for value in (west, south, east, north)):
        raise ValueError("bbox coordinates must be finite")
    if west >= east or south >= north:
        raise ValueError("bbox must have positive width and height")
    return west, south, east, north


def temporal_bounds(date_from: str, date_to: str) -> tuple[str, str]:
    """Expand bare dates (YYYY-MM-DD) to a whole-day UTC interval; keep full timestamps."""
    start = f"{date_from}T00:00:00Z" if len(date_from) == 10 else date_from
    end = f"{date_to}T23:59:59Z" if len(date_to) == 10 else date_to
    return start, end


def parse_datetime(value: str) -> datetime:
    """Parse ISO 8601 (``Z`` suffix, up to nanosecond fractions) into an aware UTC datetime."""
    text = value.strip().replace("Z", "+00:00").replace("z", "+00:00")
    text = re.sub(r"(\.\d{6})\d+", r"\1", text)
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def coverage_pct(footprint: dict | None, bbox) -> float:
    """Percentage (0-100) of bbox area covered by a GeoJSON footprint, in degree space."""
    if not footprint:
        return 0.0
    query = box(*validate_bbox(bbox))
    geometry = shape(footprint)
    if not geometry.is_valid:
        geometry = geometry.buffer(0)
    if geometry.is_empty:
        return 0.0
    return float(min(100.0, 100.0 * geometry.intersection(query).area / query.area))


# --- CMR parsing --------------------------------------------------------------------------------

def _ring(text: str) -> list[tuple[float, float]]:
    values = [float(token) for token in text.split()]
    if len(values) < 6 or len(values) % 2:
        raise ValueError("CMR polygon ring needs an even number (>= 6) of lat/lon values")
    return [(values[i + 1], values[i]) for i in range(0, len(values), 2)]  # (lon, lat)


def _footprint(entry: dict) -> dict:
    shapes = []
    for polygon in entry.get("polygons") or []:
        rings = [polygon] if isinstance(polygon, str) else list(polygon)
        if rings:
            shapes.append(Polygon(_ring(rings[0]), [_ring(ring) for ring in rings[1:]]))
    for text in entry.get("boxes") or []:
        south, west, north, east = (float(token) for token in text.split())
        shapes.append(box(west, south, east, north))
    if not shapes:
        return {}
    geometry = unary_union([item if item.is_valid else item.buffer(0) for item in shapes])
    return mapping(geometry)


def _float_or_none(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _basename(url: str) -> str:
    return PurePosixPath(urlsplit(url).path).name


def _data_url(entry: dict) -> str | None:
    candidates = [
        link["href"] for link in entry.get("links") or []
        if isinstance(link.get("href"), str)
        and urlsplit(link["href"]).path.lower().endswith(".nc")
        and str(link.get("rel", "")).endswith("/data#")
        and not link.get("inherited")
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda href: not href.lower().startswith("https://"))  # https first
    title = str(entry.get("title", ""))
    for href in candidates:
        if PurePosixPath(_basename(href)).stem == title:
            return href
    for href in candidates:
        name = _basename(href).upper()
        if "UNCERT" not in name and "MASK" not in name:
            return href
    return candidates[0]


def _size_from_mb(value) -> int | None:
    megabytes = _float_or_none(value)
    return None if megabytes is None else int(round(megabytes * 1024**2))


def _archive_info(umm: dict, data_url: str | None) -> dict | None:
    infos = (umm.get("DataGranule") or {}).get("ArchiveAndDistributionInformation") or []
    infos = [info for info in infos if isinstance(info, dict)]
    if data_url:
        name = _basename(data_url)
        for info in infos:
            if info.get("Name") == name:
                return info
    return infos[0] if len(infos) == 1 else None


def _apply_umm(granule: EmitGranule, umm: dict) -> None:
    info = _archive_info(umm, granule.data_url)
    if info is None:
        return
    checksum = info.get("Checksum") or {}
    if checksum.get("Value") and checksum.get("Algorithm"):
        granule.checksum = str(checksum["Value"]).strip().lower()
        granule.checksum_algorithm = str(checksum["Algorithm"])
    exact = info.get("SizeInBytes")
    if isinstance(exact, int | float) and exact > 0:
        granule.size_bytes, granule.size_exact = int(exact), True
        return
    size = _float_or_none(info.get("Size"))
    unit = str(info.get("SizeUnit", "")).upper()
    if size is not None and unit in _SIZE_UNITS:
        granule.size_bytes = int(round(size * _SIZE_UNITS[unit]))
        granule.size_exact = _SIZE_UNITS[unit] == 1


def _fetch_checksums(granules: list[EmitGranule], session, *, strict: bool = False) -> None:
    by_id = {granule.concept_id: granule for granule in granules if granule.concept_id}
    ids = list(by_id)
    for start in range(0, len(ids), UMM_BATCH):
        batch = ids[start:start + UMM_BATCH]
        try:
            response = session.get(
                CMR_GRANULES_UMM, params={"concept_id[]": batch, "page_size": len(batch)},
                timeout=TIMEOUT_S,
            )
            response.raise_for_status()
            items = response.json().get("items") or []
        except (requests.RequestException, ValueError) as exc:
            if strict:
                raise
            logger.warning("CMR UMM-G checksum lookup failed: %s", type(exc).__name__)
            continue
        for item in items:
            concept_id = (item.get("meta") or {}).get("concept-id")
            if concept_id in by_id:
                _apply_umm(by_id[concept_id], item.get("umm") or {})


def search_emit(
    bbox,
    date_from: str,
    date_to: str,
    *,
    max_cloud: float = 100,
    session=None,
    short_name="EMITL3RFL",
    version="002",
    with_checksums: bool = True,
    strict_checksum_lookup: bool = False,
) -> list[EmitGranule]:
    """Search CMR for EMIT granules over bbox (W, S, E, N) and a date range, sorted by date.

    Granules whose cloud cover exceeds max_cloud are dropped (unknown cloud cover is kept).
    Checksums and exact sizes come from UMM-G when ``with_checksums``; a failed UMM-G lookup
    leaves them as None by default. Acquisition can retry the lookup with
    ``strict_checksum_lookup`` enabled.
    """
    west, south, east, north = validate_bbox(bbox)
    start, end = temporal_bounds(date_from, date_to)
    own_session = session is None
    session = session or requests.Session()
    try:
        params = {
            "short_name": short_name, "version": version,
            "bounding_box": f"{west},{south},{east},{north}",
            "temporal": f"{start},{end}", "page_size": PAGE_SIZE,
        }
        entries: list[dict] = []
        headers: dict[str, str] = {}
        for _ in range(MAX_PAGES):
            response = session.get(CMR_GRANULES_JSON, params=params, headers=headers,
                                   timeout=TIMEOUT_S)
            response.raise_for_status()
            page = (response.json().get("feed") or {}).get("entry") or []
            entries.extend(page)
            search_after = response.headers.get("CMR-Search-After")
            hits = _float_or_none(response.headers.get("CMR-Hits"))
            if not search_after or len(page) < PAGE_SIZE or (hits is not None
                                                             and len(entries) >= hits):
                break
            headers = {"CMR-Search-After": search_after}
        granules = []
        for entry in entries:
            cloud = _float_or_none(entry.get("cloud_cover"))
            if cloud is not None and cloud > max_cloud:
                continue
            footprint = _footprint(entry)
            granules.append(EmitGranule(
                id=str(entry.get("title") or entry.get("id")),
                concept_id=str(entry["id"]) if entry.get("id") else None,
                datetime=str(entry.get("time_start", "")),
                cloud_cover=cloud, footprint=footprint,
                coverage_pct=coverage_pct(footprint, (west, south, east, north)),
                data_url=_data_url(entry), size_bytes=_size_from_mb(entry.get("granule_size")),
                checksum=None, checksum_algorithm=None,
            ))
        if with_checksums and granules:
            _fetch_checksums(granules, session, strict=strict_checksum_lookup)
        granules.sort(key=lambda granule: (granule.datetime, granule.id))
        return granules
    finally:
        if own_session:
            session.close()
