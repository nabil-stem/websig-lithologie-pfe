"""Block-streamed hyperspectral fusion on the Sentinel-2 grid.

Only native HSI reflectance is interpolated: displacement, CRS change and
upsampling are composed as coordinates before one bilinear sample per band.
With ``sharpening="hybrid"`` each sampled band is then multiplied by a Sentinel-2 spatial
modulation factor (see ``sharpen.py``); the Sentinel-2 low-pass is sampled through the very same
coordinates, so the factor carries only real 10 m detail.
MHFU-former samples the registered HSI on a nested 60 m grid and infers overlapping 10 m patches.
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
from rasterio.transform import Affine
from rasterio.warp import reproject
from rasterio.windows import Window
from scipy.ndimage import map_coordinates

from . import mhfu
from .grid import CommonGrid
from .grid_build import Transform, _metric_crs, _north_up_transform
from .model import ShiftModel
from .sharpen import block_factors, fit_hybrid, select_backend, spectral_bins
from .windows import ProgressCallback


def _env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(int(os.environ.get(name, default)), high))
    except ValueError:
        return default


# scipy.ndimage releases the GIL: bands are interpolated in parallel threads (×5 on 16 cores).
# Default capped at 4: on Khouribga the COG step used 6.6 GB with every core and a 1 GB GDAL cache,
# 1.9 GB with 4 threads + 256 MB (and ×2 spectral binning) — two jobs no longer saturate a laptop.
FUSION_THREADS = _env_int("WEBSIG_FUSION_THREADS", min(os.cpu_count() or 1, 4), 1, 32)
GDAL_CACHE_MB = _env_int("WEBSIG_GDAL_CACHEMAX_MB", 256, 64, 8192)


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
    sharpening: dict | None = None
    backend: str = "cpu"


def _scaled_int16(values, scale: int, nodata: int, xp=np):
    values = xp.asarray(values, dtype=xp.float64)
    valid = xp.isfinite(values)
    # Clip before multiplication too, to avoid overflow for extreme finite input.
    limits = np.iinfo(np.int16)
    scaled = xp.rint(xp.clip(values, limits.min / scale, limits.max / scale) * scale)
    return xp.where(valid, scaled, nodata).astype(xp.int16)


def _msi_on_hsi_grid(msi, msi_affine, msi_crs, hsi_shape, hsi_affine, hsi_crs, model, grid60):
    """Sentinel-2 averaged onto the native HSI grid, displaced like the HSI ground footprint.

    The registered HSI at grid position p + d shows the ground at p, so HSI pixel q images the
    ground at X(q) - d. Shifting the Sentinel-2 georeference by + d before averaging gives
    M(q) = S2(X(q) - d): sampled through the fusion coordinates, M is the 60 m low-pass of
    Sentinel-2 at exactly the 10 m output pixel. The displacement is evaluated at the grid centre
    (an affine model varies by a few metres across a scene, far below the 60 m footprint).
    """
    dy, dx = (float(v) for v in model.evaluate(grid60.height / 2, grid60.width / 2))
    res = grid60.resolution_m
    shifted = Affine(msi_affine.a, 0.0, msi_affine.c + dx * res,
                     0.0, msi_affine.e, msi_affine.f - dy * res)
    out = np.full((msi.shape[0], *hsi_shape), np.nan, dtype="float32")
    for k in range(msi.shape[0]):
        reproject(
            source=np.asarray(msi[k], dtype="float32"), destination=out[k],
            src_transform=shifted, src_crs=msi_crs, src_nodata=np.nan,
            dst_transform=hsi_affine, dst_crs=hsi_crs, dst_nodata=np.nan,
            resampling=Resampling.average,
        )
    return out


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
    sharpening: str = "bilinear", hsi_band_names: list[str] | None = None,
    backend: str | None = None, mhfu_hsi_bin: int = 1,
) -> FusionResult:
    """Write MSI then good HSI bands on the native MSI grid, without mutation.

    Transforms are (a,b,c,d,e,f), as in CommonGrid. Sample moving at p+d(p):
    dx>0 samples east and dy>0 samples south, in common-grid pixel units.
    Bilinear and hybrid fusion stream rows_per_block rows per iteration. Their backend is
    "auto" | "cpu" | "gpu" (default: WEBSIG_USE_GPU, else auto).
    MHFU-former runs on CPU with native bands, averaging mhfu_hsi_bin bands after inference.
    """
    methods = {"bilinear": "bilinéaire", "hybrid": "hybride", "mhfu": "MHFU-former"}
    if sharpening not in methods:
        raise ValueError("sharpening must be 'bilinear', 'hybrid' or 'mhfu'")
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
    if hsi_band_names is not None and len(hsi_band_names) != len(wavelengths):
        raise ValueError("hsi_band_names must have one entry per HSI band")
    selected = np.flatnonzero(good)
    if not np.isfinite(msi_wavelengths).all() or not np.isfinite(wavelengths[selected]).all():
        raise ValueError("output wavelengths must be finite")

    if sharpening == "mhfu":
        if not np.allclose([msi_affine.a, -msi_affine.e], 10.0):
            raise ValueError("MHFU-former requiert une grille Sentinel-2 à 10 m.")
        if mhfu_hsi_bin not in (1, 2, 3):
            raise ValueError("mhfu_hsi_bin must be 1, 2 or 3")
        model_hsi, model_msi = mhfu.input_band_indices(wavelengths, good, msi_band_names)
        model_good = np.zeros_like(good)
        model_good[model_hsi] = True
        # A prepared scene can already have dropped channels in the atmospheric gaps.
        bins = spectral_bins(wavelengths, model_good, fwhm, mhfu_hsi_bin, max_gap_nm=20)
        model_position = np.empty(len(wavelengths), dtype=int)
        model_position[model_hsi] = np.arange(model_hsi.size)
        output_groups = [model_position[group] for group in bins.groups]
        output_wl, output_fwhm, output_names = bins.wavelengths_nm, bins.fwhm_nm, bins.names
        if hsi_band_names is not None and mhfu_hsi_bin == 1:
            output_names = [hsi_band_names[group[0]] for group in bins.groups]
    else:
        output_wl = wavelengths[selected]
        output_fwhm = None if fwhm is None else fwhm[selected]
        output_names = [hsi_band_names[i] if hsi_band_names is not None else f"HSI_b{i + 1:03d}"
                        for i in selected]

    bands = [
        {"index": i + 1, "name": name, "source": "Sentinel-2",
         "wavelength_nm": float(msi_wavelengths[i]), "fwhm_nm": None}
        for i, name in enumerate(msi_band_names)
    ]
    for i, name in enumerate(output_names):
        bands.append({
            "index": len(bands) + 1,
            "name": name,
            "source": "HSI",
            "wavelength_nm": float(output_wl[i]),
            "fwhm_nm": (float(output_fwhm[i])
                        if output_fwhm is not None and np.isfinite(output_fwhm[i]) else None),
        })
    count = len(bands)
    n_msi = msi.shape[0]
    height, width = msi.shape[1:]
    transformer = Transformer.from_crs(msi_crs, hsi_crs, always_xy=True)
    out_path = Path(out_path)
    bands_path = out_path.with_name(out_path.stem + "_bands.json")
    if out_path.exists() or bands_path.exists():
        raise FileExistsError("fusion outputs must not overwrite existing files")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    def registered_coordinates(target, rows, cols, row_start=0):
        row, col = np.mgrid[row_start:row_start + rows, :cols].astype("float64")
        x = target.c + (col + 0.5) * target.a
        y = target.f + (row + 0.5) * target.e
        col60 = (x - common_affine.c) / common_affine.a - 0.5
        row60 = (y - common_affine.f) / common_affine.e - 0.5
        dy, dx = model.evaluate(row60, col60)
        shifted_x = common_affine.c + (col60 + dx + 0.5) * common_affine.a
        shifted_y = common_affine.f + (row60 + dy + 0.5) * common_affine.e
        source_x, source_y = transformer.transform(shifted_x, shifted_y)
        source_col = (source_x - hsi_affine.c) / hsi_affine.a - 0.5
        source_row = (source_y - hsi_affine.f) / hsi_affine.e - 0.5
        return np.stack([source_row, source_col])

    def output_block(ms_block):
        block = np.empty((count, *ms_block.shape[1:]), dtype="int16")
        block[:n_msi] = _scaled_int16(ms_block, scale, nodata)
        return block

    def sample(image, coordinates):
        return ndi.map_coordinates(image, coordinates, output=xp.float32, order=1,
                                   mode="constant", cval=np.nan, prefilter=False)

    def interpolated_blocks():
        for row_start in range(0, height, rows_per_block):
            rows = min(rows_per_block, height - row_start)
            coordinates = xp.asarray(registered_coordinates(msi_affine, rows, width, row_start))
            ms_block = msi[:, row_start:row_start + rows]
            factors = None
            if fit is not None:
                ms_up = xp.stack([sample(ms_lr_dev[k], coordinates) for k in range(n_msi)])
                factors = block_factors(fit, ms_block, ms_up, xp)
            block = output_block(ms_block)

            def interpolate(position: int, coordinates=coordinates, factors=factors):
                values = sample(hsi_dev[position], coordinates)
                factor = None if factors is None else factors.factor(position)
                if factor is not None:
                    values *= factor
                return _scaled_int16(values, scale, nodata, xp)

            positions = range(len(selected))
            if be.name == "gpu":
                # Bands run back to back on the device; one device-to-host copy per block.
                block[n_msi:] = be.to_host(xp.stack([interpolate(p) for p in positions]))
            elif FUSION_THREADS > 1 and len(selected) > 1:
                with ThreadPoolExecutor(FUSION_THREADS) as pool:
                    results = pool.map(interpolate, positions)
                    for p, values in zip(positions, results, strict=True):
                        block[n_msi + p] = values
            else:
                for p in positions:
                    block[n_msi + p] = interpolate(p)
            yield row_start, block

    def mhfu_blocks():
        ratio = mhfu.RATIO
        coarse = Affine(ratio * msi_affine.a, 0, msi_affine.c, 0,
                        ratio * msi_affine.e, msi_affine.f)
        rows, cols = (height + ratio - 1) // ratio, (width + ratio - 1) // ratio
        coordinates = registered_coordinates(coarse, rows, cols)
        hsi_lr = np.empty((len(model_hsi), rows, cols), dtype=np.float32)
        for band, index in enumerate(model_hsi):
            image = np.asarray(hsi[index], dtype=np.float32)
            map_coordinates(image, coordinates, output=hsi_lr[band], order=1,
                            mode="constant", cval=np.nan, prefilter=False)
        for y, values in mhfu.predict_rows(hsi_lr, msi, model_msi, output_groups, FUSION_THREADS):
            block = output_block(msi[:, y:y + values.shape[1]])
            for band, image in enumerate(values, n_msi):
                block[band] = _scaled_int16(image, scale, nodata)
            yield y, block

    if sharpening == "mhfu":
        blocks = mhfu_blocks()
        block_count = len(mhfu.patch_starts(height))
        backend_name = "cpu"
        sharpening_info = {
            "method": "mhfu", "backend": "cpu (ONNX Runtime)", "checkpoint": mhfu.CHECKPOINT,
            "hsi_input_bands": int(model_hsi.size),
        }
    else:
        be = select_backend(backend)
        xp, ndi = be.xp, be.ndimage
        hsi_sel = np.ascontiguousarray(hsi[selected], dtype="float32")
        fit = ms_lr = None
        if sharpening == "hybrid":
            if progress:
                progress(0.0, "fusion", "Affinement hybride : ajustement à 60 m")
            ms_lr = _msi_on_hsi_grid(
                msi, msi_affine, msi_crs, hsi_sel.shape[1:], hsi_affine, hsi_crs, model, grid60,
            )
            fit = fit_hybrid(hsi_sel, ms_lr, wavelengths[selected], list(msi_band_names))
        hsi_dev = xp.asarray(hsi_sel)
        ms_lr_dev = None if ms_lr is None else xp.asarray(ms_lr)
        blocks = interpolated_blocks()
        block_count = (height + rows_per_block - 1) // rows_per_block
        backend_name = be.name
        sharpening_info = fit.summary() if fit is not None else {"method": "bilinear"}
        sharpening_info["backend"] = f"{be.name} ({be.device})"

    method = methods[sharpening]
    if progress:
        progress(0.0, "fusion", f"Fusion {method} · bloc 0/{block_count}")
    # Performance (measured on Khouribga, 258 bands × 2267 × 2389): a PIXEL-interleaved DEFLATE
    # temporary file made GDAL decompress every tile once per band while building overviews
    # (> 10 min on one core). The temporary file is therefore BAND-interleaved with fast
    # compression; the final COG is still PIXEL-interleaved (one read = one full spectrum).
    gdal_env = rasterio.Env(GDAL_CACHEMAX=GDAL_CACHE_MB * 1024**2,
                            GDAL_NUM_THREADS=str(FUSION_THREADS))
    with gdal_env, TemporaryDirectory(prefix=".fusion-", dir=out_path.parent) as temporary:
        temporary_path = Path(temporary) / "fusion.tif"
        with rasterio.open(
            temporary_path, "w", driver="GTiff", width=width, height=height,
            count=count, dtype="int16", crs=msi_crs, transform=msi_affine, nodata=nodata,
            tiled=True, blockxsize=512, blockysize=512, compress="DEFLATE", zlevel=1,
            predictor=2, interleave="band", BIGTIFF="IF_SAFER",
        ) as dst:
            for block_index, (row_start, block) in enumerate(blocks, 1):
                dst.write(block, window=Window(0, row_start, width, block.shape[1]))
                if progress:
                    # Reserve the last fraction for overviews, COG conversion and sidecar.
                    progress(0.8 * block_index / block_count, "fusion",
                             f"Fusion {method} · bloc {block_index}/{block_count}")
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
            "NUM_THREADS": str(FUSION_THREADS),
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
        "sharpening": sharpening_info,
    }
    bands_path.write_text(json.dumps(metadata, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if progress:
        progress(1.0, "fusion", f"Fusion {method} · bloc {block_count}/{block_count}")
    return FusionResult(
        out_path, bands_path, count, n_msi, len(output_names), width, height,
        msi_crs, out_path.stat().st_size, sharpening_info, backend_name,
    )
