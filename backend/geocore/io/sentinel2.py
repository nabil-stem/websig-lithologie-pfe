"""Sentinel-2 L2A SAFE mosaics with nearest-neighbour sampling and BOA calibration."""

from contextlib import ExitStack
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.merge import merge
from rasterio.vrt import WarpedVRT

from geocore.m3_coregistration import S2_BANDS
from geocore.m3_coregistration.grid import snap_bounds

from .scene import RasterStack

S2_FUSION_BANDS = ["B02", "B03", "B04", "B08", "B05", "B06", "B07", "B8A", "B11", "B12"]
S2_NATIVE_RES: dict[str, int] = {name: values[2] for name, values in S2_BANDS.items()}
S2_NATIVE_RES["SCL"] = 20


def find_band_files(
    safe_root: str | Path, band: str, resolution_m: int | None = None,
) -> list[Path]:
    """Find every matching tile recursively, including nested SAFE directories."""
    resolution = "*" if resolution_m is None else str(resolution_m)
    return sorted(Path(safe_root).rglob(f"*_{band}_{resolution}m.jp2"))


def read_boa_offsets(safe_root: str | Path) -> tuple[float, float]:
    """Read scalar BOA calibration; reject differing offsets/quantifications across tiles."""
    offsets, quantifications = set(), set()
    for path in sorted(Path(safe_root).rglob("MTD_MSIL2A.xml")):
        for node in ElementTree.parse(path).getroot().iter():
            tag = node.tag.rsplit("}", 1)[-1]
            if tag == "BOA_ADD_OFFSET" and node.text:
                offsets.add(float(node.text))
            elif tag == "BOA_QUANTIFICATION_VALUE" and node.text:
                quantifications.add(float(node.text))
    if len(offsets) > 1 or len(quantifications) > 1:
        raise ValueError("SAFE products must share scalar BOA calibration")
    offset = next(iter(offsets), -1000.0)
    quantification = next(iter(quantifications), 10000.0)
    if not np.isfinite(offset) or not np.isfinite(quantification) or quantification <= 0:
        raise ValueError("Invalid BOA offset or quantification")
    return offset, quantification


def _mosaic(
    paths: list[Path], bounds: tuple[float, float, float, float], crs: str, resolution_m: float,
) -> tuple[np.ndarray, tuple]:
    if not paths:
        raise FileNotFoundError("No matching Sentinel-2 tile files")
    with ExitStack() as context:
        sources = []
        for path in paths:
            source = context.enter_context(rasterio.open(path))
            if source.crs != rasterio.crs.CRS.from_user_input(crs):
                source = context.enter_context(WarpedVRT(
                    source, crs=crs, src_nodata=0, nodata=0, resampling=Resampling.nearest,
                ))
            sources.append(source)
        data, transform = merge(
            sources, bounds=bounds, res=resolution_m, nodata=0,
            indexes=[1], resampling=Resampling.nearest, method="first",
        )
    return data[0], tuple(transform[:6])


def read_s2_l2a(
    safe_root: str | Path,
    bounds: tuple[float, float, float, float],
    crs: str = "EPSG:32629",
    bands: list[str] = S2_FUSION_BANDS,
    resolution_m: float = 10.0,
) -> RasterStack:
    """Mosaic DN tiles on outward-snapped bounds; DN zero never becomes reflectance."""
    if not bands or any(band not in S2_BANDS for band in bands):
        raise ValueError("bands must contain Sentinel-2 fusion band names")
    bounds = snap_bounds(bounds, resolution_m)
    offset, quantification = read_boa_offsets(safe_root)
    arrays = []
    for band in bands:
        dn, transform = _mosaic(
            find_band_files(safe_root, band, S2_NATIVE_RES[band]), bounds, crs, resolution_m,
        )
        values = (dn.astype(np.float32) + np.float32(offset)) / np.float32(quantification)
        values[dn == 0] = np.nan
        arrays.append(values)
    quality, _ = _mosaic(find_band_files(safe_root, "SCL", 20), bounds, crs, resolution_m)
    return RasterStack(
        data=np.stack(arrays), transform=transform,
        crs=rasterio.crs.CRS.from_user_input(crs).to_string(),
        band_names=list(bands), wavelengths_nm=np.array([S2_BANDS[band][0] for band in bands]),
        fwhm_nm=np.array([S2_BANDS[band][1] for band in bands]),
        good=np.ones(len(bands), dtype=bool), quality=quality.astype(np.uint8),
    )
