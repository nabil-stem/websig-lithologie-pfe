"""XYZ PNG tiles (EPSG:3857) read by windows from job rasters — the browser never gets a cube.

Adapted from ../Phosphate_Coregistration/src/phosphate_coreg/webapp/rasters.py (GeoPhos).
"""

from __future__ import annotations

import io
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.warp import reproject, transform_bounds

EDGE = 20037508.342789244
TILE = 256
# Rendering is CPU/IO heavy (GDAL): cap concurrent renders per API process so a browser asking for
# 30 tiles at once cannot starve health checks and other requests (seen in production testing).
_RENDER_SLOTS = threading.BoundedSemaphore(4)


def _valid(values: np.ndarray, nodata) -> np.ndarray:
    ok = np.isfinite(values)
    if nodata is not None and np.isfinite(nodata):
        ok &= values != nodata
    return ok


@lru_cache(maxsize=64)
def stretch(path: str, mtime: float, bands: tuple[int, ...]) -> tuple[tuple[float, float], ...]:
    """2–98 % percentile range per band from a decimated read (uses overviews when present)."""
    with rasterio.open(path) as ds:
        h, w = min(ds.height, 512), min(ds.width, 512)
        data = ds.read(list(bands), out_shape=(len(bands), h, w)).astype("float64")
        out = []
        for band in data:
            v = band[_valid(band, ds.nodata)]
            out.append(tuple(np.percentile(v, [2, 98])) if v.size else (0.0, 1.0))
        return tuple(out)


@lru_cache(maxsize=512)
def render_tile(path: str, mtime: float, bands: tuple[int, ...], z: int, x: int, y: int) -> bytes:
    span = EDGE * 2 / 2**z
    left, right = -EDGE + span * x, -EDGE + span * (x + 1)
    top, bottom = EDGE - span * y, EDGE - span * (y + 1)
    rgba = np.zeros((TILE, TILE, 4), np.uint8)
    with rasterio.Env(GDAL_CACHEMAX=64 * 1024**2), rasterio.open(path) as ds:
        b = transform_bounds(ds.crs, "EPSG:3857", *ds.bounds, densify_pts=8)
        if right > b[0] and left < b[2] and top > b[1] and bottom < b[3]:
            values = np.full((len(bands), TILE, TILE), np.nan, np.float32)
            src_nodata = ds.nodata if ds.nodata is not None else np.nan
            reproject(
                rasterio.band(ds, list(bands)), values,
                dst_transform=from_bounds(left, bottom, right, top, TILE, TILE),
                dst_crs="EPSG:3857", src_nodata=src_nodata, dst_nodata=np.nan,
                resampling=Resampling.bilinear if z >= 12 else Resampling.average, num_threads=1,
            )
            valid = np.all(_valid(values, ds.nodata), axis=0)
            ranges = stretch(path, mtime, bands)
            channels = [0, 1, 2] if len(bands) == 3 else [0, 0, 0]
            for out_c, in_c in enumerate(channels):
                lo, hi = ranges[in_c]
                scaled = np.clip((values[in_c] - lo) / max(hi - lo, 1e-9), 0, 1)
                rgba[:, :, out_c] = np.nan_to_num(scaled * 255).astype(np.uint8)
            rgba[:, :, 3] = valid.astype(np.uint8) * 255
    buf = io.BytesIO()
    Image.fromarray(rgba).save(buf, format="PNG", compress_level=3)
    return buf.getvalue()


def tile_png(path: Path, bands: tuple[int, ...], z: int, x: int, y: int) -> bytes:
    with _RENDER_SLOTS:
        return render_tile(str(path), path.stat().st_mtime, bands, z, x, y)


@lru_cache(maxsize=256)
def _preview_bands(path: str, mtime: float) -> tuple[int, ...] | None:
    with rasterio.open(path) as ds:
        tag = ds.tags().get("source_bands")
    return tuple(int(v) for v in tag.split(",")) if tag else None


def preview_source_bands(path: Path) -> tuple[int, ...] | None:
    """1-based reflectance bands rendered by a scene preview COG (tag written at preparation)."""
    return _preview_bands(str(path), path.stat().st_mtime)


def raster_info(path: Path) -> dict:
    with rasterio.open(path) as ds:
        return {
            "bounds_wgs84": list(transform_bounds(ds.crs, "EPSG:4326", *ds.bounds, densify_pts=12)),
            "count": ds.count, "width": ds.width, "height": ds.height, "crs": str(ds.crs),
            "descriptions": list(ds.descriptions),
        }
