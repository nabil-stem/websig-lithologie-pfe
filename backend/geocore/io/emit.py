"""EMIT L3 native-grid hyperslabs (coordinate handling adapted from the prior prototypes)."""

from pathlib import Path

import numpy as np
from netCDF4 import Dataset

from .scene import RasterStack


def read_emit_l3(
    path: str | Path,
    bbox_wgs84: tuple[float, float, float, float],
    margin_deg: float = 0.01,
) -> RasterStack:
    """Slice pixel centres inside bbox plus margin without resampling the native grid."""
    if len(bbox_wgs84) != 4 or not np.isfinite(bbox_wgs84).all():
        raise ValueError("bbox_wgs84 must contain four finite coordinates")
    west, south, east, north = bbox_wgs84
    if west >= east or south >= north or not np.isfinite(margin_deg) or margin_deg < 0:
        raise ValueError("bbox must have positive dimensions and margin_deg must be nonnegative")
    with Dataset(path) as ds:
        variable = ds["reflectance"]
        if variable.dimensions != ("bands", "lat", "lon"):
            raise ValueError("EMIT L3 reflectance dimensions must be (bands, lat, lon)")
        lat = np.asarray(ds["lat"][:], dtype=float)
        lon = np.asarray(ds["lon"][:], dtype=float)
        if lat.size < 2 or lon.size < 2 or not np.isfinite(lat).all() or not np.isfinite(lon).all():
            raise ValueError("EMIT coordinates must contain at least two finite centres per axis")
        dx, dy = float(lon[1] - lon[0]), float(lat[1] - lat[0])
        if dx <= 0 or dy >= 0:
            raise ValueError("EMIT requires ascending longitude and descending latitude")
        if not np.allclose(np.diff(lon), dx) or not np.allclose(np.diff(lat), dy):
            raise ValueError("EMIT coordinates must form a regular grid")
        cols = np.flatnonzero((lon >= west - margin_deg) & (lon <= east + margin_deg))
        rows = np.flatnonzero((lat >= south - margin_deg) & (lat <= north + margin_deg))
        if not cols.size or not rows.size:
            raise ValueError("EMIT does not overlap bbox plus margin")
        x = slice(int(cols[0]), int(cols[-1]) + 1)
        y = slice(int(rows[0]), int(rows[-1]) + 1)
        # Only coordinates and band metadata are read whole; the cube uses one hyperslab.
        data = np.ma.asarray(variable[:, y, x], dtype=np.float32).filled(np.nan)
        data[(data == -9999) | ~np.isfinite(data)] = np.nan
        params = ds.groups["sensor_band_parameters"]
        good = np.asarray(params["good_wavelengths"][:]) == 1
        data[~good] = np.nan
        quality = np.ma.asarray(
            ds.groups["masks"]["cloud_probability"][y, x], dtype=np.float32,
        ).filled(np.nan)
        quality[quality == -9999] = np.nan
        return RasterStack(
            data=data,
            transform=(dx, 0.0, float(lon[cols[0]] - dx / 2),
                       0.0, dy, float(lat[rows[0]] - dy / 2)),
            crs="EPSG:4326",
            band_names=[f"emit_b{index:03d}" for index in range(1, data.shape[0] + 1)],
            wavelengths_nm=np.asarray(params["wavelengths"][:], dtype=float),
            fwhm_nm=np.asarray(params["fwhm"][:], dtype=float),
            good=good, quality=quality,
        )
