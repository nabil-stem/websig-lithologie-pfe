"""Common MSI/HSI grids, ported from Phosphate_Detection_/src/recalage.py."""

from dataclasses import dataclass

import numpy as np
from pyproj import CRS
from rasterio.transform import Affine, array_bounds
from rasterio.warp import Resampling, reproject

from .grid import CommonGrid, common_grid_from_bounds
from .synth_bands import S2_BANDS, synthesize_band

# Same coefficient order as CommonGrid.transform (Affine, not to_gdal()).
Transform = tuple[float, float, float, float, float, float]


def _north_up_transform(transform: Transform) -> Affine:
    """Validate x=a*col+c, y=e*row+f, with positive a and negative e."""
    if len(transform) != 6 or not np.isfinite(transform).all():
        raise ValueError("transform must contain six finite Affine coefficients")
    affine = Affine(*transform)
    if affine.a <= 0 or affine.e >= 0 or affine.b != 0 or affine.d != 0:
        raise ValueError("transform must be north-up with no rotation")
    return affine


def _metric_crs(crs: str) -> CRS:
    parsed = CRS.from_user_input(crs)
    if not parsed.is_projected or any(
        axis.unit_conversion_factor != 1 for axis in parsed.axis_info[:2]
    ):
        raise ValueError("MSI/common grid CRS must be projected in metres")
    return parsed


@dataclass
class CoGridded:
    """Float32 co-gridded bands; NaN denotes unavailable reflectance."""

    reference: np.ndarray
    moving: np.ndarray
    grid: CommonGrid
    band: str
    hsi_bands_used: list[int]
    clear_fraction: float


def build_common_grids(
    msi_band: np.ndarray, msi_transform: Transform, msi_crs: str,
    hsi_cube: np.ndarray, hsi_transform: Transform, hsi_crs: str,
    hsi_wavelengths_nm: np.ndarray, hsi_good: np.ndarray,
    bounds: tuple[float, float, float, float] | None = None,
    band: str = "B08", resolution_m: float = 60.0,
    hsi_quality: np.ndarray | None = None, max_cloud_probability: float = 0.5,
) -> CoGridded:
    """Average MSI and bilinearly reproject a good-band HSI FWHM mean.

    Transform tuples use CommonGrid's (a,b,c,d,e,f) coefficient order. Inputs
    contain reflectance with NaN nodata and are never modified. Quality values
    above the threshold (or missing quality) mask native HSI pixels before warp.
    """
    msi_band = np.asarray(msi_band)
    hsi_cube = np.asarray(hsi_cube)
    if msi_band.ndim != 2 or not all(msi_band.shape):
        raise ValueError("msi_band must be a nonempty 2-D array")
    if hsi_cube.ndim != 3 or not all(hsi_cube.shape):
        raise ValueError("hsi_cube must be a nonempty (bands, rows, cols) array")
    msi_affine = _north_up_transform(msi_transform)
    hsi_affine = _north_up_transform(hsi_transform)
    _metric_crs(msi_crs)
    if band not in S2_BANDS:
        raise ValueError(f"unsupported Sentinel-2 band: {band}")
    if not 0 <= max_cloud_probability <= 1:
        raise ValueError("max_cloud_probability must be between 0 and 1")
    wavelengths = np.asarray(hsi_wavelengths_nm)
    good = np.asarray(hsi_good, dtype=bool)
    if wavelengths.shape != (hsi_cube.shape[0],) or good.shape != wavelengths.shape:
        raise ValueError("HSI wavelengths and good flags must have one entry per band")
    center_nm, width_nm, _ = S2_BANDS[band]
    moving_native = synthesize_band(hsi_cube, wavelengths, center_nm, width_nm, good)
    moving_native[~np.isfinite(moving_native)] = np.nan
    if hsi_quality is not None:
        quality = np.asarray(hsi_quality)
        if quality.shape != hsi_cube.shape[1:]:
            raise ValueError("hsi_quality must match the HSI spatial shape")
        moving_native[(quality > max_cloud_probability) | ~np.isfinite(quality)] = np.nan
    if bounds is None:
        bounds = array_bounds(*msi_band.shape, msi_affine)
    grid = common_grid_from_bounds(bounds, msi_crs, resolution_m)

    def to_grid(image: np.ndarray, affine: Affine, crs: str, method: Resampling):
        destination = np.full((grid.height, grid.width), np.nan, dtype="float32")
        reproject(
            source=np.where(np.isfinite(image), image, np.nan).astype("float32"),
            destination=destination,
            src_transform=affine, src_crs=crs, src_nodata=np.nan,
            dst_transform=Affine(*grid.transform), dst_crs=grid.crs, dst_nodata=np.nan,
            resampling=method,
        )
        return destination

    reference = to_grid(msi_band, msi_affine, msi_crs, Resampling.average)
    moving = to_grid(moving_native, hsi_affine, hsi_crs, Resampling.bilinear)
    used = np.flatnonzero(good & (np.abs(wavelengths - center_nm) <= width_nm / 2))
    return CoGridded(
        reference, moving, grid, band, used.tolist(),
        float(np.mean(np.isfinite(reference) & np.isfinite(moving))),
    )
