"""Prepared float32 scenes, independent of the application and its schema models."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import Affine
from rasterio.warp import transform_bounds
from rasterio.windows import Window, from_bounds

# Same order as CommonGrid.transform (Affine coefficients, not Affine.to_gdal()).
# x = a * col + b * row + c; y = d * col + e * row + f.
Transform = tuple[float, float, float, float, float, float]


@dataclass
class RasterStack:
    """Band-first reflectance fractions; NaN represents nodata and unusable bands."""

    data: np.ndarray
    transform: Transform
    crs: str
    band_names: list[str]
    wavelengths_nm: np.ndarray
    fwhm_nm: np.ndarray | None
    good: np.ndarray
    quality: np.ndarray | None


def _data_path(data_dir: str | Path, relative: str) -> Path:
    root = Path(data_dir).resolve()
    path = (root / relative).resolve()
    if Path(relative).is_absolute() or not path.is_relative_to(root):
        raise ValueError("Scene paths must be relative to data_dir")
    return path


def write_scene(
    out_dir: str | Path,
    scene_id: str,
    stack: RasterStack,
    *,
    sensor: str,
    kind: str,
    acquired_at: str,
    roi_geojson: dict,
    data_dir: str | Path,
) -> Path:
    """Write a new prepared scene, refusing to overwrite an existing scene directory."""
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", scene_id) or scene_id in {".", ".."}:
        raise ValueError("Invalid scene_id")
    data = np.asarray(stack.data)
    if data.ndim != 3 or min(data.shape) < 1:
        raise ValueError("data must have nonempty (bands, rows, cols) dimensions")
    count, height, width = data.shape
    if len(stack.band_names) != count or np.shape(stack.wavelengths_nm) != (count,):
        raise ValueError("Band metadata must match the number of raster bands")
    if np.shape(stack.good) != (count,) or (
        stack.fwhm_nm is not None and np.shape(stack.fwhm_nm) != (count,)
    ):
        raise ValueError("good and fwhm_nm must have one value per band")
    if stack.quality is not None and stack.quality.shape != (height, width):
        raise ValueError("quality must match the raster grid")
    scene_dir = Path(out_dir).resolve() / scene_id
    root = Path(data_dir).resolve()
    relative = (scene_dir / "reflectance.tif").relative_to(root).as_posix()
    scene_dir.mkdir(parents=True, exist_ok=False)
    profile = {
        "driver": "GTiff", "height": height, "width": width, "count": count,
        "dtype": "float32", "crs": stack.crs, "transform": Affine(*stack.transform),
        "nodata": -9999.0, "tiled": True, "blockxsize": 256, "blockysize": 256,
        "compress": "DEFLATE", "predictor": 3,
    }
    raster_path = scene_dir / "reflectance.tif"
    with rasterio.open(raster_path, "w", **profile) as dst:
        for index in range(count):
            values = np.array(data[index], dtype=np.float32, copy=True)
            if not stack.good[index]:
                values[:] = np.nan
            values[~np.isfinite(values)] = -9999
            dst.write(values, index + 1)
            dst.set_band_description(index + 1, stack.band_names[index])
    quality_path = None
    if stack.quality is not None:
        quality = np.asarray(stack.quality)
        floating = np.issubdtype(quality.dtype, np.floating)
        quality_profile = {
            **profile, "count": 1, "dtype": "float32" if floating else "uint8",
            "nodata": -9999 if floating else 0, "predictor": 3 if floating else 2,
        }
        values = np.where(np.isfinite(quality), quality, -9999) if floating else quality
        with rasterio.open(scene_dir / "quality.tif", "w", **quality_profile) as dst:
            dst.write(values.astype(quality_profile["dtype"]), 1)
        quality_path = (scene_dir / "quality.tif").relative_to(root).as_posix()
    with raster_path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest = {
        "scene_id": scene_id, "sensor": sensor, "kind": kind, "acquired_at": acquired_at,
        "roi_geojson": roi_geojson, "crs": stack.crs, "raster_path": relative,
        "reflectance_scale": 1.0, "nodata": -9999.0,
        "bands": [
            {
                "index": index + 1, "name": stack.band_names[index],
                "wavelength_nm": float(stack.wavelengths_nm[index]),
                "fwhm_nm": None if stack.fwhm_nm is None else float(stack.fwhm_nm[index]),
                "good": bool(stack.good[index]),
            }
            for index in range(count)
        ],
        "quality_mask_path": quality_path, "checksum_sha256": checksum,
    }
    manifest_path = scene_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return manifest_path


def read_scene(
    manifest: dict,
    data_dir: str | Path,
    bounds: tuple | None = None,
    bounds_crs: str | None = None,
) -> RasterStack:
    """Read only the pixel window covering bounds, clipped to the scene's extent."""
    bands = manifest["bands"]
    with rasterio.open(_data_path(data_dir, manifest["raster_path"])) as src:
        window = None
        if bounds is not None:
            if len(bounds) != 4 or not np.isfinite(bounds).all():
                raise ValueError("bounds must contain four finite coordinates")
            if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
                raise ValueError("bounds must have positive width and height")
            if bounds_crs is not None:
                bounds = transform_bounds(bounds_crs, src.crs, *bounds)
            fractional = from_bounds(*bounds, transform=src.transform)
            left = max(0, math.floor(round(fractional.col_off, 8)))
            top = max(0, math.floor(round(fractional.row_off, 8)))
            right = min(src.width, math.ceil(round(fractional.col_off + fractional.width, 8)))
            bottom = min(src.height, math.ceil(round(fractional.row_off + fractional.height, 8)))
            if right <= left or bottom <= top:
                raise ValueError("bounds do not overlap the scene")
            window = Window(left, top, right - left, bottom - top)
        data = src.read([band["index"] for band in bands], window=window, masked=True)
        data = data.astype(np.float32).filled(np.nan)
        if manifest.get("nodata") is not None:
            data[data == manifest["nodata"]] = np.nan
        data *= np.float32(manifest.get("reflectance_scale", 1.0))
        good = np.array([band.get("good", True) for band in bands], dtype=bool)
        data[~good] = np.nan
        transform = tuple(src.window_transform(window)[:6]) if window else tuple(src.transform[:6])
        crs = src.crs.to_string()
        quality = None
        if manifest.get("quality_mask_path"):
            with rasterio.open(_data_path(data_dir, manifest["quality_mask_path"])) as mask:
                if (mask.shape, mask.transform, mask.crs) != (src.shape, src.transform, src.crs):
                    raise ValueError("quality mask must use the reflectance grid")
                if np.issubdtype(np.dtype(mask.dtypes[0]), np.floating):
                    quality = mask.read(1, window=window, masked=True).filled(np.nan)
                else:
                    quality = mask.read(1, window=window)
    widths = [band.get("fwhm_nm") for band in bands]
    return RasterStack(
        data=data, transform=transform, crs=crs,
        band_names=[band["name"] for band in bands],
        wavelengths_nm=np.array([band["wavelength_nm"] for band in bands]),
        fwhm_nm=None if all(value is None for value in widths) else np.array(widths, dtype=float),
        good=good, quality=quality,
    )
