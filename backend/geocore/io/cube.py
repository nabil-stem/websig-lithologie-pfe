"""Windowed, budgeted reads of the fused COG (M3 output) for Module 4.

The full Khouribga-centre cube is 258 bands × 2267 × 2389 (≈ 5.6 GB as float32): Module 4 never
loads it. It reads the window around the seeds and, when that window exceeds a pixel budget, a
decimated version served by the COG overviews (factor 2, 4, 8, 16).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.windows import Window, from_bounds

Transform = tuple[float, float, float, float, float, float]   # rasterio Affine order


@dataclass
class CubeWindow:
    data: np.ndarray            # (B, H, W) float32 reflectance, NaN = nodata
    transform: Transform        # rasterio Affine order (a, b, c, d, e, f)
    crs: str
    band_indexes: list[int]     # 1-based indexes in the COG, same order as data
    names: list[str]
    sources: list[str]          # "Sentinel-2" | "HSI"
    wavelengths_nm: np.ndarray
    overview_factor: int
    resolution_m: float


def read_cube_window(
    cog_path: Path, meta: dict, bounds: tuple[float, float, float, float],
    band_indexes: list[int], *, max_pixels: int = 400_000,
) -> CubeWindow:
    """Read `band_indexes` inside `bounds` (cube CRS), decimating to stay within `max_pixels`."""
    if not band_indexes:
        raise ValueError("Aucune bande demandée")
    by_index = {b["index"]: b for b in meta["bands"]}
    with rasterio.open(cog_path) as src:
        full = Window(0, 0, src.width, src.height)
        window = from_bounds(*bounds, transform=src.transform)
        window = window.round_offsets().round_lengths().intersection(full)
        if window.width < 2 or window.height < 2:
            raise ValueError("La zone autour des graines est hors du cube fusionné")
        factor = 1
        for candidate in (1, 2, 4, 8, 16, 32):
            factor = candidate
            if math.ceil(window.height / factor) * math.ceil(window.width / factor) <= max_pixels:
                break
        overviews = src.overviews(band_indexes[0])
        crs = str(src.crs)
    if factor > 1 and factor in overviews:
        # Read the pre-averaged overview level directly: a decimated `out_shape` read of a
        # 248-band PIXEL-interleaved COG with average resampling took 98 s vs ~1 s here.
        with rasterio.open(cog_path, overview_level=overviews.index(factor)) as ov:
            win_ov = from_bounds(*bounds, transform=ov.transform)
            win_ov = win_ov.round_offsets().round_lengths().intersection(
                Window(0, 0, ov.width, ov.height))
            raw = ov.read(band_indexes, window=win_ov, masked=True)
            transform = tuple(ov.window_transform(win_ov))[:6]
        return _cube_window(raw, meta, by_index, band_indexes, transform, crs, factor)
    with rasterio.open(cog_path) as src:
        out_h, out_w = math.ceil(window.height / factor), math.ceil(window.width / factor)
        raw = src.read(
            band_indexes, window=window, out_shape=(len(band_indexes), out_h, out_w),
            resampling=Resampling.average if factor > 1 else Resampling.nearest, masked=True,
        )
        base = src.window_transform(window)
        sx, sy = window.width / out_w, window.height / out_h
        transform = (base.a * sx, base.b, base.c, base.d, base.e * sy, base.f)
    return _cube_window(raw, meta, by_index, band_indexes, transform, crs, factor)


def _cube_window(raw, meta, by_index, band_indexes, transform, crs, factor) -> CubeWindow:
    data = raw.astype("float32").filled(np.nan) / float(meta["scale"])
    return CubeWindow(
        data=data, transform=transform, crs=crs, band_indexes=list(band_indexes),
        names=[by_index[i]["name"] for i in band_indexes],
        sources=[by_index[i]["source"] for i in band_indexes],
        wavelengths_nm=np.array([by_index[i]["wavelength_nm"] for i in band_indexes], float),
        overview_factor=factor, resolution_m=abs(transform[0]),
    )
