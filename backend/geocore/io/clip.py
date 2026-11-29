"""Strict clipping of a prepared stack to the ROI polygon drawn in the WebSIG (Module 2).

Windowed reads use the polygon's bounding box; every pixel whose centre falls outside the polygon
then becomes nodata (NaN), so no information from outside the drawn ROI reaches Modules 3–4.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from rasterio.warp import transform_geom
from shapely.geometry import shape

MAX_VERTICES = 500


def validate_roi(roi: dict) -> tuple[float, float, float, float]:
    """Check a WGS 84 GeoJSON Polygon and return its bounds (w, s, e, n)."""
    if not isinstance(roi, dict) or roi.get("type") != "Polygon":
        raise ValueError("L'emprise doit être un polygone GeoJSON")
    try:
        geom = shape(roi)
    except Exception as exc:  # noqa: BLE001 — any malformed GeoJSON
        raise ValueError("Polygone d'emprise illisible") from exc
    if len(roi["coordinates"][0]) > MAX_VERTICES + 1:
        raise ValueError(f"Polygone trop détaillé ({MAX_VERTICES} sommets au maximum)")
    if geom.is_empty or geom.area <= 0 or not geom.is_valid:
        raise ValueError("Polygone d'emprise invalide (auto-intersection ou surface nulle)")
    w, s, e, n = geom.bounds
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ValueError("Polygone hors des coordonnées WGS 84")
    return w, s, e, n


def clip_to_polygon(stack, roi_wgs84: dict):
    """Return (stack with pixels outside the polygon set to NaN, fraction of pixels kept)."""
    geom = transform_geom("EPSG:4326", stack.crs, roi_wgs84)
    _, height, width = stack.data.shape
    outside = geometry_mask([geom], out_shape=(height, width),
                            transform=Affine(*stack.transform), all_touched=False, invert=False)
    data = np.array(stack.data, dtype=np.float32, copy=True)
    data[:, outside] = np.nan
    quality = stack.quality
    if quality is not None and np.issubdtype(np.asarray(quality).dtype, np.floating):
        quality = np.where(outside, np.nan, quality)
    kept = float((~outside).mean())
    if kept == 0:
        raise ValueError("Le polygone d'emprise ne recouvre aucun pixel de la scène")
    return replace(stack, data=data, quality=quality), kept
