"""Sentinel-2 L2A search on Earth Search STAC and windowed COG reads over HTTP."""

from __future__ import annotations

import logging
import math
import re
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np
import rasterio
import requests
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.errors import RasterioIOError
from rasterio.transform import Affine
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window, from_bounds

from geocore.io.scene import RasterStack
from geocore.io.sentinel2 import S2_FUSION_BANDS
from geocore.m3_coregistration import S2_BANDS
from geocore.m3_coregistration.grid import snap_bounds

from .cmr_emit import coverage_pct, temporal_bounds, validate_bbox

logger = logging.getLogger(__name__)

STAC_SEARCH_URL = "https://earth-search.aws.element84.com/v1/search"
COLLECTION = "sentinel-2-l2a"
PAGE_LIMIT = 100
MAX_PAGES = 20
TIMEOUT_S = (15.0, 60.0)
QUANTIFICATION = 10000.0
BOA_OFFSET_DN = 1000.0
RETRY_DELAY_S = 1.0
ASSET_TO_BAND = {
    "blue": "B02", "green": "B03", "red": "B04", "rededge1": "B05", "rededge2": "B06",
    "rededge3": "B07", "nir": "B08", "nir08": "B8A", "swir16": "B11", "swir22": "B12",
    "scl": "SCL",
}
_BAND_NAMES = set(ASSET_TO_BAND.values())

Progress = Callable[[float, str, str], None]


@dataclass
class S2Item:
    id: str
    datetime: str
    cloud_cover: float | None
    footprint: dict
    coverage_pct: float
    epsg: int
    mgrs: str
    boa_offset_applied: bool | None
    processing_baseline: str | None
    assets: dict[str, str]  # band name (B02…B12, SCL) → href


# --- search -------------------------------------------------------------------------------------

def _epsg(properties: dict, assets: dict, mgrs: str, footprint: dict) -> int:
    sources = [properties] + [asset for asset in assets.values() if isinstance(asset, dict)]
    for source in sources:
        if source.get("proj:epsg"):
            return int(source["proj:epsg"])
        code = source.get("proj:code")
        if isinstance(code, str) and code.upper().startswith("EPSG:"):
            return int(code.split(":", 1)[1])
    zone = properties.get("mgrs:utm_zone") or (int(mgrs[:2]) if mgrs[:2].isdigit() else None)
    if zone is None:
        raise ValueError("STAC item has no projection information")
    band = str(properties.get("mgrs:latitude_band") or mgrs[2:3]).upper()
    if band:
        north = band >= "N"
    else:
        coordinates = np.asarray(footprint.get("coordinates", [[[0, 0]]])[0], dtype=float)
        north = float(np.mean(coordinates[:, 1])) >= 0
    return (32600 if north else 32700) + int(zone)


def _mgrs(item_id: str, properties: dict) -> str:
    zone = properties.get("mgrs:utm_zone")
    band = properties.get("mgrs:latitude_band")
    square = properties.get("mgrs:grid_square")
    if zone is not None and band and square:
        return f"{int(zone):02d}{band}{square}"
    match = re.search(r"_(\d{2}[C-X][A-Z]{2})_", item_id)
    return match.group(1) if match else ""


def _float_or_none(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _parse_item(feature: dict, bbox) -> S2Item:
    properties = feature.get("properties") or {}
    raw_assets = feature.get("assets") or {}
    assets: dict[str, str] = {}
    for key, asset in raw_assets.items():
        band = ASSET_TO_BAND.get(key, key if key in _BAND_NAMES else None)
        href = asset.get("href") if isinstance(asset, dict) else None
        if band and isinstance(href, str):
            assets[band] = href
    item_id = str(feature.get("id"))
    mgrs = _mgrs(item_id, properties)
    footprint = feature.get("geometry") or {}
    applied = properties.get("earthsearch:boa_offset_applied")
    baseline = properties.get("s2:processing_baseline")
    return S2Item(
        id=item_id, datetime=str(properties.get("datetime", "")),
        cloud_cover=_float_or_none(properties.get("eo:cloud_cover")),
        footprint=footprint, coverage_pct=coverage_pct(footprint, bbox),
        epsg=_epsg(properties, raw_assets, mgrs, footprint), mgrs=mgrs,
        boa_offset_applied=None if applied is None else bool(applied),
        processing_baseline=None if baseline is None else str(baseline), assets=assets,
    )


def search_s2(bbox, date_from, date_to, *, max_cloud=100, session=None) -> list[S2Item]:
    """POST a STAC search (follows ``next`` links), drop items above max_cloud, sort by date."""
    bbox = validate_bbox(bbox)
    start, end = temporal_bounds(date_from, date_to)
    own_session = session is None
    session = session or requests.Session()
    try:
        body: dict | None = {
            "collections": [COLLECTION], "bbox": list(bbox),
            "datetime": f"{start}/{end}", "limit": PAGE_LIMIT,
        }
        url, method = STAC_SEARCH_URL, "POST"
        features: list[dict] = []
        for _ in range(MAX_PAGES):
            if method == "POST":
                response = session.post(url, json=body, timeout=TIMEOUT_S)
            else:
                response = session.get(url, timeout=TIMEOUT_S)
            response.raise_for_status()
            payload = response.json()
            features.extend(payload.get("features") or [])
            link = next((item for item in payload.get("links") or []
                         if item.get("rel") == "next" and item.get("href")), None)
            if link is None or not payload.get("features"):
                break
            url = link["href"]
            method = str(link.get("method", "GET")).upper()
            if method == "POST":
                next_body = link.get("body")
                body = {**body, **next_body} if link.get("merge") and next_body else next_body
                body = body if body is not None else {}
        items = []
        for feature in features:
            item = _parse_item(feature, bbox)
            if item.cloud_cover is not None and item.cloud_cover > max_cloud:
                continue
            items.append(item)
        items.sort(key=lambda item: (item.datetime, item.id))
        return items
    finally:
        if own_session:
            session.close()


# --- windowed read ------------------------------------------------------------------------------

def dn_offset(item: S2Item) -> float:
    """DN offset to subtract before dividing by 10000 (Earth Search / baseline rule)."""
    if item.boa_offset_applied is True:
        return 0.0
    try:
        baseline = float(item.processing_baseline) if item.processing_baseline else None
    except ValueError:
        baseline = None
    if baseline is not None and baseline >= 4.0:
        return BOA_OFFSET_DN
    return 0.0


def _default_opener(href: str):
    return rasterio.open(href)


def _read_reprojected(
    opener, href: str, dst_shape: tuple[int, int], dst_transform: Affine, dst_crs: CRS,
    dst_bounds: tuple[float, float, float, float], max_retries: int,
) -> np.ndarray | None:
    """Read only the source window covering dst_bounds and nearest-resample it onto dst grid."""
    for attempt in range(max_retries + 1):
        try:
            with opener(href) as src:
                src_bounds = dst_bounds
                if src.crs != dst_crs:
                    src_bounds = transform_bounds(dst_crs, src.crs, *dst_bounds, densify_pts=21)
                fractional = from_bounds(*src_bounds, transform=src.transform)
                col0 = max(0, math.floor(round(fractional.col_off, 6)) - 1)
                row0 = max(0, math.floor(round(fractional.row_off, 6)) - 1)
                col1 = min(src.width,
                           math.ceil(round(fractional.col_off + fractional.width, 6)) + 1)
                row1 = min(src.height,
                           math.ceil(round(fractional.row_off + fractional.height, 6)) + 1)
                if col1 <= col0 or row1 <= row0:
                    return None
                window = Window(col0, row0, col1 - col0, row1 - row0)
                values = src.read(1, window=window)
                destination = np.zeros(dst_shape, dtype=values.dtype)
                reproject(
                    values, destination, src_transform=src.window_transform(window),
                    src_crs=src.crs, src_nodata=0, dst_transform=dst_transform,
                    dst_crs=dst_crs, dst_nodata=0, resampling=Resampling.nearest,
                )
                return destination
        except RasterioIOError as exc:
            if attempt >= max_retries:
                raise
            delay = RETRY_DELAY_S * 2**attempt
            logger.warning("S2 read failed (%s), retry %d/%d in %.1f s",
                           type(exc).__name__, attempt + 1, max_retries, delay)
            time.sleep(delay)
    return None


def read_s2_window(
    items: list[S2Item],
    bounds_wgs84,
    *,
    crs: str | None = None,
    resolution_m: float = 10.0,
    bands: Sequence[str] = S2_FUSION_BANDS,
    progress: Progress | None = None,
    max_retries: int = 3,
    opener: Callable[[str], object] | None = None,
    read_threads: int = 8,
    include_scl: bool = True,
) -> RasterStack:
    """Mosaic the needed windows of the items' COGs onto an outward-snapped projected grid.

    Items are mosaicked in the given order (first valid value wins); every item gets its own
    reflectance rule (see ``dn_offset``) before mosaicking; DN 0 is nodata (NaN). Resampling is
    nearest everywhere, so 20 m bands are replicated on the 10 m grid. ``quality`` is the SCL
    mosaic (uint8, 0 = nodata) or None when no item has an SCL asset. ``opener`` (href →
    rasterio dataset context manager) is injectable for tests; default ``rasterio.open``.
    ``include_scl=False`` skips the SCL reads (``quality`` is then None).
    """
    if not items:
        raise ValueError("items must contain at least one Sentinel-2 item")
    bands = list(bands)
    if not bands or any(band not in S2_BANDS for band in bands):
        raise ValueError("bands must contain Sentinel-2 band names (B02…B12)")
    if not math.isfinite(resolution_m) or resolution_m <= 0:
        raise ValueError("resolution_m must be finite and positive")
    west, south, east, north = validate_bbox(bounds_wgs84)
    dst_crs = CRS.from_user_input(crs or f"EPSG:{items[0].epsg}")
    projected = transform_bounds("EPSG:4326", dst_crs, west, south, east, north, densify_pts=21)
    xmin, ymin, xmax, ymax = snap_bounds(projected, resolution_m)
    width = int(round((xmax - xmin) / resolution_m))
    height = int(round((ymax - ymin) / resolution_m))
    dst_transform = Affine(resolution_m, 0.0, xmin, 0.0, -resolution_m, ymax)
    dst_bounds = (xmin, ymin, xmax, ymax)
    opener = opener or _default_opener
    has_scl = include_scl and any("SCL" in item.assets for item in items)
    steps = bands + (["SCL"] if has_scl else [])
    data = np.full((len(bands), height, width), np.nan, dtype=np.float32)
    quality = np.zeros((height, width), dtype=np.uint8) if has_scl else None
    env = {
        "GDAL_HTTP_MAX_RETRY": str(max_retries), "GDAL_HTTP_RETRY_DELAY": "2",
        "GDAL_HTTP_CONNECTTIMEOUT": "15", "GDAL_HTTP_TIMEOUT": "60",
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    }
    # HTTP range reads are I/O-bound: fetch every (band, item) window concurrently. GDAL config
    # options are thread-local, so each worker opens its own rasterio.Env. Mosaicking below stays
    # sequential in item order, so "first valid value wins" is unchanged.
    jobs = [(band, i) for band in steps for i, item in enumerate(items) if band in item.assets]

    def fetch(job):
        band, i = job
        with rasterio.Env(**env):
            return job, _read_reprojected(opener, items[i].assets[band], (height, width),
                                          dst_transform, dst_crs, dst_bounds, max_retries)

    results: dict = {}
    with ThreadPoolExecutor(max(1, min(read_threads, len(jobs) or 1))) as pool:
        for done, (job, dn) in enumerate(pool.map(fetch, jobs), 1):
            results[job] = dn
            if progress:
                progress(0.95 * done / max(len(jobs), 1), "sentinel2",
                         f"{job[0]} {done}/{len(jobs)}")
    with rasterio.Env(**env):
        for step_index, band in enumerate(steps):
            for i, item in enumerate(items):
                dn = results.pop((band, i), None)
                if dn is None:
                    continue
                valid = dn != 0
                if band == "SCL":
                    fill = (quality == 0) & valid
                    quality[fill] = dn[fill].astype(np.uint8)
                    continue
                target = data[step_index]
                fill = np.isnan(target) & valid
                values = (dn[fill].astype(np.float32) - np.float32(dn_offset(item)))
                target[fill] = values / np.float32(QUANTIFICATION)
    if progress:
        progress(1.0, "sentinel2", f"{len(steps)}/{len(steps)}")
    return RasterStack(
        data=data, transform=tuple(dst_transform[:6]), crs=dst_crs.to_string(),
        band_names=bands, wavelengths_nm=np.array([S2_BANDS[band][0] for band in bands]),
        fwhm_nm=np.array([S2_BANDS[band][1] for band in bands]),
        good=np.ones(len(bands), dtype=bool), quality=quality,
    )
