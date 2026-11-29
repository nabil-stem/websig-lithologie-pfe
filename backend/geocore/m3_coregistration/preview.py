"""Light true-colour preview COG for the map.

Rendering an RGB tile from the 258-band PIXEL-interleaved fused COG decompresses all 258 bands
per tile (~6 s for a low-zoom tile). A 3-band uint8 COG of Sentinel-2 B04/B03/B02 (same 10 m grid)
serves the same picture in milliseconds. Stretch: 2–98 % per band, computed once, written in tags.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from geocore.io.preview import write_rgb_cog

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
    return write_rgb_cog(out_path, rgb, transform, crs, percentiles=percentiles,
                         tags={"source": "Sentinel-2 B04/B03/B02"})
