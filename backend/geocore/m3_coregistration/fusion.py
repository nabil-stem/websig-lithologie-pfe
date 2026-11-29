"""Block-streamed single-interpolation fusion, ported from recalage.py.

Only native HSI reflectance is interpolated: displacement, CRS change and
upsampling are composed as coordinates before one bilinear sample per band.
"""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
from pyproj import CRS, Transformer
from rasterio.enums import Resampling
from rasterio.shutil import copy as copy_raster
from rasterio.windows import Window
from scipy.ndimage import map_coordinates

from .grid import CommonGrid
from .grid_build import Transform, _metric_crs, _north_up_transform
from .model import ShiftModel
from .windows import ProgressCallback

# scipy.ndimage releases the GIL: bands are interpolated in parallel threads
# (×5 on 16 cores, measured on a full-AOI block of 248 bands).
FUSION_THREADS = max(1, min(int(os.environ.get("WEBSIG_FUSION_THREADS", os.cpu_count() or 1)), 32))


@dataclass
class FusionResult:
    """Fused COG and the matching band-metadata sidecar."""

    path: Path
    bands_json_path: Path
    band_count: int
    msi_band_count: int
    hsi_band_count: int
    width: int
    height: int
    crs: str
    size_bytes: int


def _scaled_int16(values: np.ndarray, scale: int, nodata: int) -> np.ndarray:
    values = np.asarray(values, dtype="float64")
    valid = np.isfinite(values)
    # Clip before multiplication too, to avoid overflow for extreme finite input.
    limits = np.iinfo(np.int16)
    scaled = np.rint(np.clip(values, limits.min / scale, limits.max / scale) * scale)
    return np.where(valid, scaled, nodata).astype("int16")


def fuse_to_cog(
    out_path: str | Path, *,
    msi: np.ndarray, msi_transform: Transform, msi_crs: str,
    msi_band_names: list[str], msi_wavelengths_nm: np.ndarray,
    hsi: np.ndarray, hsi_transform: Transform, hsi_crs: str,
    hsi_wavelengths_nm: np.ndarray, hsi_good: np.ndarray,
    hsi_fwhm_nm: np.ndarray | None,
    model: ShiftModel, grid60: CommonGrid,
    scale: int = 10_000, nodata: int = -9999, rows_per_block: int = 128,
    progress: ProgressCallback | None = None,
) -> FusionResult:
    """Write MSI then good HSI bands on the native MSI grid, without mutation.

    Transforms are (a,b,c,d,e,f), as in CommonGrid. Sample moving at p+d(p):
    dx>0 samples east and dy>0 samples south, in common-grid pixel units.
    Output/coordinate arrays contain at most rows_per_block rows. COG conversion
    reads a temporary tiled GTiff; it does not resample the full-resolution data.
    """
    msi, hsi = np.asarray(msi), np.asarray(hsi)
    if any(cube.ndim != 3 or not all(cube.shape) for cube in (msi, hsi)):
        raise ValueError("MSI and HSI must be nonempty (bands, rows, cols) arrays")
    msi_affine = _north_up_transform(msi_transform)
    hsi_affine = _north_up_transform(hsi_transform)
    common_affine = _north_up_transform(grid60.transform)
    if _metric_crs(msi_crs) != CRS.from_user_input(grid60.crs):
        raise ValueError("MSI and common grid must use the same projected CRS")
    if not isinstance(rows_per_block, (int, np.integer)) or rows_per_block < 1:
        raise ValueError("rows_per_block must be a positive integer")
    if not isinstance(scale, (int, np.integer)) or scale <= 0:
        raise ValueError("scale must be a positive integer")
    if not isinstance(nodata, (int, np.integer)) or not -32768 <= nodata <= 32767:
        raise ValueError("nodata must be representable as int16")
    msi_wavelengths = np.asarray(msi_wavelengths_nm)
    wavelengths = np.asarray(hsi_wavelengths_nm)
    good = np.asarray(hsi_good, dtype=bool)
    fwhm = None if hsi_fwhm_nm is None else np.asarray(hsi_fwhm_nm)
    if len(msi_band_names) != msi.shape[0] or msi_wavelengths.shape != (msi.shape[0],):
        raise ValueError("MSI names and wavelengths must have one entry per band")
    if wavelengths.shape != (hsi.shape[0],) or good.shape != wavelengths.shape:
        raise ValueError("HSI wavelengths and good flags must have one entry per band")
    if fwhm is not None and fwhm.shape != wavelengths.shape:
        raise ValueError("hsi_fwhm_nm must have one entry per HSI band")
    selected = np.flatnonzero(good)
    if not np.isfinite(msi_wavelengths).all() or not np.isfinite(wavelengths[selected]).all():
        raise ValueError("output wavelengths must be finite")

    bands = [
        {"index": i + 1, "name": name, "source": "Sentinel-2",
         "wavelength_nm": float(msi_wavelengths[i]), "fwhm_nm": None}
        for i, name in enumerate(msi_band_names)
    ]
    for i in selected:
        bands.append({
            "index": len(bands) + 1, "name": f"HSI_b{i + 1:03d}", "source": "HSI",
            "wavelength_nm": float(wavelengths[i]),
            "fwhm_nm": float(fwhm[i]) if fwhm is not None and np.isfinite(fwhm[i]) else None,
        })
    count = len(bands)
    height, width = msi.shape[1:]
    transformer = Transformer.from_crs(msi_crs, hsi_crs, always_xy=True)
    out_path = Path(out_path)
    bands_path = out_path.with_name(out_path.stem + "_bands.json")
    if out_path.exists() or bands_path.exists():
        raise FileExistsError("fusion outputs must not overwrite existing files")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    block_count = (height + rows_per_block - 1) // rows_per_block
    if progress:
        progress(0.0, "fusion", f"Bloc 0/{block_count}")
    # Performance (measured on Khouribga, 258 bands × 2267 × 2389): a PIXEL-interleaved DEFLATE
    # temporary file made GDAL decompress every tile once per band while building overviews
    # (> 10 min on one core). The temporary file is therefore BAND-interleaved with fast
    # compression; the final COG is still PIXEL-interleaved (one read = one full spectrum).
    gdal_env = rasterio.Env(GDAL_CACHEMAX=1024 * 1024**2, GDAL_NUM_THREADS="ALL_CPUS")
    with gdal_env, TemporaryDirectory(prefix=".fusion-", dir=out_path.parent) as temporary:
        temporary_path = Path(temporary) / "fusion.tif"
        with rasterio.open(
            temporary_path, "w", driver="GTiff", width=width, height=height,
            count=count, dtype="int16", crs=msi_crs, transform=msi_affine, nodata=nodata,
            tiled=True, blockxsize=512, blockysize=512, compress="DEFLATE", zlevel=1,
            predictor=2, interleave="band", BIGTIFF="IF_SAFER",
        ) as dst:
            for block_index, row_start in enumerate(range(0, height, rows_per_block), 1):
                rows = min(rows_per_block, height - row_start)
                row, col = np.mgrid[row_start:row_start + rows, :width].astype("float64")
                x = msi_affine.c + (col + 0.5) * msi_affine.a
                y = msi_affine.f + (row + 0.5) * msi_affine.e
                col60 = (x - common_affine.c) / common_affine.a - 0.5
                row60 = (y - common_affine.f) / common_affine.e - 0.5
                dy, dx = model.evaluate(row60, col60)
                shifted_x = common_affine.c + (col60 + dx + 0.5) * common_affine.a
                shifted_y = common_affine.f + (row60 + dy + 0.5) * common_affine.e
                source_x, source_y = transformer.transform(shifted_x, shifted_y)
                source_col = (source_x - hsi_affine.c) / hsi_affine.a - 0.5
                source_row = (source_y - hsi_affine.f) / hsi_affine.e - 0.5
                coordinates = np.stack([source_row, source_col])
                block = np.empty((count, rows, width), dtype="int16")
                block[:msi.shape[0]] = _scaled_int16(
                    msi[:, row_start:row_start + rows], scale, nodata,
                )
                def interpolate(job: tuple[int, int], coordinates=coordinates, block=block) -> None:
                    output_index, source_index = job
                    # Floating output is essential even if the input array has integer dtype.
                    values = map_coordinates(
                        hsi[source_index], coordinates, output=np.float64, order=1,
                        mode="constant", cval=np.nan, prefilter=False,
                    )
                    block[output_index] = _scaled_int16(values, scale, nodata)

                jobs = list(enumerate(selected, msi.shape[0]))
                if FUSION_THREADS > 1 and len(jobs) > 1:
                    with ThreadPoolExecutor(FUSION_THREADS) as pool:
                        list(pool.map(interpolate, jobs))
                else:
                    for job in jobs:
                        interpolate(job)
                dst.write(block, window=Window(0, row_start, width, rows))
                if progress:
                    # Reserve the last fraction for overviews, COG conversion and sidecar.
                    progress(0.8 * block_index / block_count, "fusion",
                             f"Bloc {block_index}/{block_count}")
            for band in bands:
                dst.set_band_description(band["index"], band["name"])
            dst.scales = [1.0 / scale] * count
            dst.offsets = [0.0] * count
            # Small synthetic rasters need explicit levels: AUTO alone skips these.
            levels = [factor for factor in (2, 4, 8, 16) if min(height, width) // factor >= 1]
            if levels:
                if progress:
                    progress(0.82, "cog", "Construction des aperçus (pyramides)")
                dst.build_overviews(levels, Resampling.average)

        if progress:
            progress(0.9, "cog", "Écriture du Cloud-Optimized GeoTIFF")
        options = {
            "BLOCKSIZE": 512, "COMPRESS": "DEFLATE", "PREDICTOR": "YES",
            "OVERVIEWS": "AUTO", "BIGTIFF": "IF_SAFER", "OVERVIEW_RESAMPLING": "AVERAGE",
            "NUM_THREADS": "ALL_CPUS",
        }
        # COG only gained the INTERLEAVE option in GDAL 3.11. Earlier versions
        # always use PIXEL, so omitting the unsupported option is the fallback.
        gdal_version = tuple(int(part) for part in rasterio.__gdal_version__.split(".")[:2])
        if gdal_version >= (3, 11):
            options["INTERLEAVE"] = "PIXEL"
        copy_raster(temporary_path, out_path, driver="COG", **options)

    metadata = {
        "crs": msi_crs, "transform": list(msi_transform), "width": width, "height": height,
        "scale": int(scale), "nodata": int(nodata), "bands": bands,
    }
    bands_path.write_text(json.dumps(metadata, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if progress:
        progress(1.0, "fusion", f"Bloc {block_count}/{block_count}")
    return FusionResult(
        out_path, bands_path, count, msi.shape[0], len(selected), width, height,
        msi_crs, out_path.stat().st_size,
    )
