"""Light 3-band uint8 COG previews for map display.

Rendering a map tile from a many-band, pixel-interleaved reflectance file decompresses every band
of every touched block at full resolution (~2 s per tile for a 10-band scene, and the API saturates
when a browser requests 20–30 tiles at once). A 3-band uint8 COG with overviews serves the same
picture in milliseconds. Stretch: 2–98 % per band, computed once and stored in the tags.
"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.shutil import copy as copy_raster
from rasterio.transform import Affine

Transform = tuple[float, float, float, float, float, float]   # rasterio Affine order


def write_rgb_cog(out_path, rgb: np.ndarray, transform: Transform, crs: str, *,
                  tags: dict | None = None, percentiles: tuple[float, float] = (2.0, 98.0)) -> Path:
    """Write a 3-band uint8 COG (nodata 0) from reflectance (3, H, W) with NaN as nodata."""
    rgb = np.asarray(rgb, dtype="float32")
    if rgb.ndim != 3 or rgb.shape[0] != 3:
        raise ValueError("rgb must be shaped (3, H, W)")
    valid = np.isfinite(rgb).all(axis=0)
    out = np.zeros(rgb.shape, dtype="uint8")
    ranges = []
    for i in range(3):
        values = rgb[i][valid]
        lo, hi = (np.percentile(values, percentiles) if values.size else (0.0, 1.0))
        ranges.append((float(lo), float(hi)))
        scaled = np.clip((rgb[i] - lo) / max(hi - lo, 1e-9), 0, 1) * 254 + 1   # 0 = nodata
        out[i] = np.where(valid, np.rint(scaled), 0).astype("uint8")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".preview-", dir=out_path.parent) as tmp:
        tmp_path = Path(tmp) / "rgb.tif"
        with rasterio.open(
            tmp_path, "w", driver="GTiff", width=out.shape[2], height=out.shape[1], count=3,
            dtype="uint8", nodata=0, crs=crs, transform=Affine(*transform), photometric="RGB",
            tiled=True, blockxsize=512, blockysize=512, compress="DEFLATE",
        ) as dst:
            dst.write(out)
            dst.update_tags(stretch=str(ranges), percentiles=str(percentiles), **(tags or {}))
            levels = [f for f in (2, 4, 8, 16) if min(out.shape[1:]) // f >= 1]
            if levels:
                dst.build_overviews(levels, Resampling.average)
        copy_raster(tmp_path, out_path, driver="COG", COMPRESS="DEFLATE", BLOCKSIZE=512,
                    OVERVIEWS="AUTO", OVERVIEW_RESAMPLING="AVERAGE")
    return out_path


def preview_band_indexes(band_names: list[str], wavelengths_nm, good) -> list[int]:
    """0-based (R, G, B): Sentinel-2 B04/B03/B02, else the good bands nearest 650/550/470 nm."""
    if {"B04", "B03", "B02"} <= set(band_names):
        return [band_names.index(b) for b in ("B04", "B03", "B02")]
    wl = np.asarray(wavelengths_nm, dtype=float)
    ok = np.asarray(good, dtype=bool) & np.isfinite(wl)
    if ok.sum() < 3:
        raise ValueError("Pas assez de bandes valides pour un aperçu couleur")
    candidates = np.flatnonzero(ok)
    return [int(candidates[np.argmin(np.abs(wl[candidates] - target))])
            for target in (650, 550, 470)]
