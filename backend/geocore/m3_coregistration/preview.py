"""Light true-colour preview COG for the map.

Rendering an RGB tile from the 258-band PIXEL-interleaved fused COG decompresses all 258 bands
per tile (~6 s for a low-zoom tile). A 3-band uint8 COG of Sentinel-2 B04/B03/B02 (same 10 m grid)
serves the same picture in milliseconds. Stretch: 2–98 % per band, computed once, written in tags.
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
RGB_BANDS = ("B04", "B03", "B02")


def write_rgb_preview(
    out_path, msi: np.ndarray, band_names: list[str], transform: Transform, crs: str,
    *, percentiles: tuple[float, float] = (2.0, 98.0),
) -> Path:
    """Write a 3-band uint8 COG (nodata 0) from the MSI stack (reflectance, NaN nodata)."""
    missing = [b for b in RGB_BANDS if b not in band_names]
    if missing:
        raise ValueError(f"Bandes absentes pour l'aperçu couleur : {', '.join(missing)}")
    rgb = np.stack([msi[band_names.index(b)] for b in RGB_BANDS]).astype("float32")
    valid = np.isfinite(rgb).all(axis=0)
    out = np.zeros(rgb.shape, dtype="uint8")
    ranges = []
    for i in range(3):
        values = rgb[i][valid]
        lo, hi = (np.percentile(values, percentiles) if values.size else (0.0, 1.0))
        ranges.append((float(lo), float(hi)))
        scaled = np.clip((rgb[i] - lo) / max(hi - lo, 1e-9), 0, 1) * 254 + 1   # 0 reserved: nodata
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
            dst.update_tags(stretch=str(ranges), source="Sentinel-2 B04/B03/B02",
                            percentiles=str(percentiles))
            levels = [f for f in (2, 4, 8, 16) if min(out.shape[1:]) // f >= 1]
            if levels:
                dst.build_overviews(levels, Resampling.average)
        copy_raster(tmp_path, out_path, driver="COG", COMPRESS="DEFLATE", BLOCKSIZE=512,
                    OVERVIEWS="AUTO", OVERVIEW_RESAMPLING="AVERAGE")
    return out_path
