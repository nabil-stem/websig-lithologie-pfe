"""Hyperspectral-only cube ("HSI direct"): EMIT on its own, without Sentinel-2, recalage or fusion.

The supervisor asked that a geologist can study the hyperspectral image directly. This writes the
very same products as the fusion (``fused_cube.tif`` COG, int16 reflectance × 10 000, PIXEL
interleaved, overviews, and its ``*_bands.json`` sidecar), so the M4 annotation, the spectral
inspector and the M5 unmixing consume it unchanged. The cube is only reprojected — once, bilinear —
from EMIT's geographic grid to the local UTM zone at the native ≈ 60 m resolution (a projected
metric grid is what the rest of the chain expects); it contains HSI bands only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
from pyproj import CRS
from pyproj.aoi import AreaOfInterest
from pyproj.database import query_utm_crs_info
from rasterio.enums import Resampling
from rasterio.shutil import copy as copy_raster
from rasterio.transform import array_bounds
from rasterio.warp import calculate_default_transform, reproject, transform_bounds

from .fusion import FUSION_THREADS, GDAL_CACHE_MB, _scaled_int16
from .grid_build import Transform, _north_up_transform
from .windows import ProgressCallback

RGB_NM = (665.0, 560.0, 490.0)   # Sentinel-2 B04 / B03 / B02 centres → closest HSI bands


@dataclass
class HsiCubeResult:
    path: Path
    bands_json_path: Path
    band_count: int
    width: int
    height: int
    crs: str
    resolution_m: float
    size_bytes: int


def utm_crs_for(bounds_wgs84: tuple[float, float, float, float]) -> CRS:
    """WGS 84 / UTM zone containing the centre of the area."""
    west, south, east, north = bounds_wgs84
    lon, lat = (west + east) / 2, (south + north) / 2
    info = query_utm_crs_info(datum_name="WGS 84",
                              area_of_interest=AreaOfInterest(lon, lat, lon, lat))
    if not info:
        raise ValueError("Aucune zone UTM trouvée pour cette emprise")
    return CRS.from_epsg(int(info[0].code))


def reproject_to_utm(cube: np.ndarray, transform: Transform, crs: str,
                     resolution_m: float | None = None, progress: ProgressCallback | None = None
                     ) -> tuple[np.ndarray, tuple, str, float]:
    """(bands, rows, cols) cube → UTM grid; returns data, transform, CRS string, pixel size."""
    affine = _north_up_transform(transform)
    rows, cols = cube.shape[1:]
    bounds = array_bounds(rows, cols, affine)              # (west, south, east, north) in crs
    src_crs = CRS.from_user_input(crs)
    wgs = transform_bounds(src_crs, "EPSG:4326", *bounds) if not src_crs.is_geographic else bounds
    dst_crs = utm_crs_for(wgs)
    if resolution_m is None:
        # Native pixel size. EMIT's 0.00054° pixel is 60 m north–south but only ≈ 51 m east–west
        # at 33° N: the larger side is kept so the cube is never oversampled (nominal GSD 60 m).
        if src_crs.is_geographic:
            lat = np.radians((wgs[1] + wgs[3]) / 2)
            resolution_m = float(round(max(abs(affine.a) * 111_320 * np.cos(lat),
                                           abs(affine.e) * 110_574)))
        else:
            resolution_m = float(max(abs(affine.a), abs(affine.e)))
    dst_transform, width, height = calculate_default_transform(
        src_crs, dst_crs, cols, rows, *bounds, resolution=resolution_m)
    out = np.full((cube.shape[0], height, width), np.nan, dtype="float32")
    for k in range(cube.shape[0]):
        reproject(source=np.asarray(cube[k], dtype="float32"), destination=out[k],
                  src_transform=affine, src_crs=src_crs, src_nodata=np.nan,
                  dst_transform=dst_transform, dst_crs=dst_crs, dst_nodata=np.nan,
                  resampling=Resampling.bilinear)
        if progress and (k % 16 == 0 or k == cube.shape[0] - 1):
            progress(0.7 * (k + 1) / cube.shape[0], "reprojection",
                     f"Bande {k + 1}/{cube.shape[0]} → UTM {resolution_m:.0f} m")
    return out, tuple(dst_transform)[:6], dst_crs.to_string(), resolution_m


def rgb_indexes(wavelengths_nm: np.ndarray) -> list[int]:
    wl = np.asarray(wavelengths_nm, float)
    return [int(np.argmin(np.abs(wl - target))) for target in RGB_NM]


def write_hsi_cube(
    out_path: str | Path, cube: np.ndarray, transform: Transform, crs: str, *,
    wavelengths_nm: np.ndarray, fwhm_nm: np.ndarray | None, band_names: list[str],
    scale: int = 10_000, nodata: int = -9999, extra_metadata: dict | None = None,
    progress: ProgressCallback | None = None,
) -> HsiCubeResult:
    """Write a projected (bands, rows, cols) reflectance cube as the fusion's COG + sidecar."""
    cube = np.asarray(cube)
    count, height, width = cube.shape
    wl = np.asarray(wavelengths_nm, float)
    if wl.shape != (count,) or len(band_names) != count:
        raise ValueError("one wavelength and one name per band are required")
    affine = _north_up_transform(transform)
    out_path = Path(out_path)
    bands_path = out_path.with_name(out_path.stem + "_bands.json")
    if out_path.exists() or bands_path.exists():
        raise FileExistsError("HSI cube outputs must not overwrite existing files")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    bands = [{"index": i + 1, "name": band_names[i], "source": "HSI",
              "wavelength_nm": float(wl[i]),
              "fwhm_nm": (float(fwhm_nm[i]) if fwhm_nm is not None and np.isfinite(fwhm_nm[i])
                          else None)}
             for i in range(count)]
    gdal_env = rasterio.Env(GDAL_CACHEMAX=GDAL_CACHE_MB * 1024**2,
                            GDAL_NUM_THREADS=str(FUSION_THREADS))
    with gdal_env, TemporaryDirectory(prefix=".hsi-", dir=out_path.parent) as temporary:
        tmp = Path(temporary) / "hsi.tif"
        with rasterio.open(tmp, "w", driver="GTiff", width=width, height=height, count=count,
                           dtype="int16", crs=crs, transform=affine, nodata=nodata, tiled=True,
                           blockxsize=256, blockysize=256, compress="DEFLATE", zlevel=1,
                           predictor=2, interleave="band", BIGTIFF="IF_SAFER") as dst:
            for k in range(count):
                dst.write(_scaled_int16(cube[k], scale, nodata), k + 1)
                dst.set_band_description(k + 1, band_names[k])
            dst.scales = [1.0 / scale] * count
            dst.offsets = [0.0] * count
            levels = [f for f in (2, 4, 8, 16) if min(height, width) // f >= 1]
            if levels:
                dst.build_overviews(levels, Resampling.average)
        if progress:
            progress(0.9, "cog", "Écriture du Cloud-Optimized GeoTIFF")
        options = {"BLOCKSIZE": 256, "COMPRESS": "DEFLATE", "PREDICTOR": "YES",
                   "OVERVIEWS": "AUTO", "BIGTIFF": "IF_SAFER", "OVERVIEW_RESAMPLING": "AVERAGE",
                   "NUM_THREADS": str(FUSION_THREADS)}
        if tuple(int(p) for p in rasterio.__gdal_version__.split(".")[:2]) >= (3, 11):
            options["INTERLEAVE"] = "PIXEL"
        copy_raster(tmp, out_path, driver="COG", **options)
    metadata = {"crs": crs, "transform": list(transform), "width": width, "height": height,
                "scale": int(scale), "nodata": int(nodata), "bands": bands,
                "sharpening": {"method": "none", "mode": "hsi_direct"}, **(extra_metadata or {})}
    bands_path.write_text(json.dumps(metadata, indent=2, allow_nan=False) + "\n", "utf-8")
    if progress:
        progress(1.0, "cog", f"{count} bandes écrites")
    return HsiCubeResult(out_path, bands_path, count, width, height, crs, abs(affine.a),
                         out_path.stat().st_size)
